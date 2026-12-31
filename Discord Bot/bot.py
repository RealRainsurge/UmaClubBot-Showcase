import asyncio
import uuid
import calendar
import json
import math
import os
import random
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

import discord
import matplotlib
from discord import app_commands
from discord.ext import commands as discord_commands
from discord.ext import tasks

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import matplotlib.ticker as ticker

TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, ".."))
sys.path.append(PROJECT_ROOT)

from Game.observability import configure_logging, get_logger, log_event
from Game.operations import health_server, runtime_health

configure_logging()
OPERATIONS_LOGGER = get_logger("umaclubbot.bot")

from gacha.gacha_banners import (
    get_banner,
    get_banner_count,
    get_banner_dates,
    get_numbered_banners,
    normalize_gacha_type,
)
from gacha.gacha_engine import build_weighted_pool
from gacha.gacha_import import ensure_gacha_data, ensure_scenario_catalogue, update_gacha_data
from gacha.gacha_names import build_support_name_lookup, build_trainee_name_lookup
from gacha.gacha_session import GachaSession
from Game.accounts import get_or_create_player
from Game.attempt_reservations import (
    initialize_attempt_reservation_table,
    restore_interrupted_attempts,
)
from Game.card_filters import (
    filter_trainee_inventory,
    get_banner_pickup_ids,
    normalize_support_category_filter,
    parse_inventory_filters,
    support_matches_category,
    trainee_inventory_sort_key,
)
from Game.challenges import (
    accept_challenge,
    cancel_active_race,
    cancel_challenge,
    cancel_stale_active_races,
    create_challenge,
    create_practice_challenge,
    decline_challenge,
    get_active_race_row,
    get_pending_challenge_for_user,
    linked_race_viewers,
)
from Game.club_context import (
    ClubAccessError,
    PermissionLevel,
    active_membership_for_viewer,
    get_club_context,
    get_club_context_by_club_id,
    list_club_contexts,
    manual_sync_request_health,
    permission_level,
    reconcile_club_memberships,
    record_audit_event,
    require_active_club_context,
    require_active_member,
    validate_installation_bindings,
)
from Game.club_admin import (
    claim_provider_archived_alert,
    complete_provider_archived_alert,
    set_installation_status,
    update_installation_configuration,
    update_installation_quotas,
)
from Game.club_policies import (
    resolve_week_policy,
    update_club_policy,
    week_number_for_day,
)
from Game.club_verification import (
    ClubVerificationError,
    ClubVerificationService,
    claim_pending_ownership_review_notifications,
    complete_ownership_review_notification,
    create_pending_application,
    decide_flagged_application,
    get_verification_application,
    set_flagged_dm_status,
)
from Game.database import (
    database_connection,
    initialize_database,
    initialize_extended_feature_tables,
    utc_now_string,
)
from Game.racetracks import racetracks_for_surface
from Game.economy import (
    get_balance,
    get_recent_grouped_transactions,
    get_transaction_history,
    group_economy_transactions,
)
from Game.emojis import (
    BANNER_EMOJI,
    CARAT_EMOJI,
    DIRT_EMOJI,
    ENHANCED_SUPPORT_CARD_SCOUT_TICKET_EMOJI,
    ENHANCED_TRAINEE_SCOUT_TICKET_EMOJI,
    GOLD_UNCAP_CRYSTAL_EMOJI,
    GROUP_EMOJI,
    GUTS_EMOJI,
    LATE_START_EMOJI,
    LONG_EMOJI,
    MEDIUM_EMOJI,
    MILE_EMOJI,
    MONTHLY_EXCUSE_EMOJI,
    PAL_EMOJI,
    POWER_EMOJI,
    PUSH_EMOJI,
    R_EMOJI,
    RAINBOW_UNCAP_CRYSTAL_EMOJI,
    RECOVER_EMOJI,
    RUN_EMOJI,
    RUSHED_EMOJI,
    SPEED_EMOJI,
    SPRINT_EMOJI,
    SR_EMOJI,
    SSR_EMOJI,
    SSR_SELECTOR_EMOJI,
    STAMINA_EMOJI,
    SUPPORT_CARD_SCOUT_TICKET_EMOJI,
    SUPPORT_CARDS_EMOJI,
    THREE_STAR_SELECTOR_EMOJI,
    TRAINEE_SCOUT_TICKET_EMOJI,
    TRAINEES_EMOJI,
    TROPHY_EMOJI,
    TURF_EMOJI,
    WIT_EMOJI,
)
from Game.game_config import FISHING_RARITY_WEIGHTS, MAX_STAT, STAT_NAMES
from Game.held_items import (
    HELD_ITEM_DEFINITIONS,
    equip_held_item,
    get_held_item,
    get_held_items,
    initialize_held_item_tables,
    selectable_aptitude_boosts,
    unequip_held_item,
)
from Game.inventory import (
    get_items,
    get_support_decks,
    get_support_inventory,
    get_team,
    get_trainee_inventory,
)
from Game.displayed_support_cards import (
    sync_displayed_support_cards_for_club,
)
from Game.interaction_security import (
    install_club_interaction_checks,
    interaction_belongs_to_owner,
)
from Game.legend_races import (
    initialize_legend_tables,
)
from Game.legend_views import (
    ACTIVE_DAILY_LEGEND_RACES,
    DailyLegendRaceView,
    DailyLegendSelectView,
    build_legend_overview_embed,
)
from Game.ura_league import (
    create_league_challenge,
    current_month_key as ura_month_key,
    dashboard_for_user as ura_dashboard_for_user,
    format_standings as format_ura_standings,
    initialize_ura_league_tables,
    mark_report_posted as mark_ura_report_posted,
    claim_pending_reports as claim_pending_ura_reports,
    phase_label as ura_phase_label,
    process_ura_calendar,
    release_report_claim as release_ura_report_claim,
    season_phase as ura_season_phase,
)
from Game.linking import (
    get_linked_viewer_id,
    get_linked_user_id,
    list_linked_players,
    link_player_identity,
    unlink_player_identity,
)
from Game.help_pages import CommandsView, build_help_messages
from Game.maintenance import (
    MAINTENANCE_MESSAGE,
    install_maintenance_interaction_checks,
    maintenance_is_enabled,
    set_maintenance_mode,
)
from Game.monthly_economy import (
    process_pending_monthly_economy_rewards,
)
from Game.outing import (
    FANS_PER_FISHING_COIN,
    FISH_DEFINITIONS,
    SQUARE_EMOJIS,
    claim_fishing_coins,
    fish_image_path,
    format_fishing_board,
    get_fish_entry,
    get_fish_inventory,
    get_fishing_coin_count,
    get_fishing_stats,
    get_outing_summary,
    get_pending_fishing_session,
    get_performance_status,
    initialize_outing_tables,
    resolve_fishing_session,
    sell_fish,
    start_fishing_session,
    get_falcon_hype_level,
)
from Game.pal_allocations import (
    get_pal_pool,
    save_pal_allocation_for_display,
)
from Game.race_views import DiscordRaceSession
from Game.raid_bosses import raid_boss_image_path
from Game.raid_views import (
    RaidLobbyView,
    create_lobby,
    lobby_embed,
)
from Game.real_gacha import (
    PermanentGachaSession,
    exchange_permanent_card,
    get_exchange_points,
    get_ticket_count,
    perform_permanent_draw,
)
from Game.rewards import (
    initialize_reward_tables,
)
from Game.reward_periods import (
    monthly_period_completed_at,
    weekly_period_completed_at,
)
from Game.scenario_notices import pending_notice
from Game.scenario_notice_views import ScenarioNoticeView, deliver_scenario_notices, restore_scenario_notice_views
from Game.scenario_links import (
    automatic_scenario_links_enabled,
    sync_scenario_link_changes,
)
from Game.stats import (
    cache_team_stats,
    calculate_uma_stats,
)
from Game.star_pieces import (
    acquire_trainee,
    get_star_piece_inventory,
    get_star_unlock_info,
    star_unlock_trainee,
)
from Game.support_decks import (
    equip_support,
    get_allocated_support_copies,
    get_effective_support_copies,
    get_support_deck,
    unequip_support,
)
from Game.teams import equip_trainee, unequip_trainee
from Game.teams import get_team as get_game_team
from Game.uma_moe_cache import request_health
from Game.titles import (
    equip_title,
    format_title_unlock_date,
    get_equipped_title,
    get_titles,
    title_image_path,
)
from Game.upgrades import (
    apply_support_uncap_crystals,
    get_support_upgrade_info,
)
from Game.weekly_economy import (
    process_pending_weekly_economy_rewards,
)
from Game.club_state import (
    claim_membership_events,
    claim_report_delivery,
    complete_membership_event_delivery,
    complete_report_delivery,
    load_historical_months as load_club_history,
    load_future_excuses as load_club_future_excuses,
    load_members as load_club_members,
    load_monthly_reports,
    load_strikes as load_club_strikes,
    load_weekly_reports,
    release_membership_event_delivery,
    release_report_delivery,
    save_future_excuses as save_club_future_excuses,
    save_members as save_club_members,
)
from club.api import get_circle_snapshot, get_uma_moe_client
from club.historical_import import update_history_async
from club.sync import sync_async as run_sync_async
LIVE_SYNC_SUCCESS_MESSAGE = "Club data and due reports were processed successfully."
UMA_MOE_ATTRIBUTION = "Data provided by uma.moe • https://uma.moe/"
from app_core.project_config import load_project_config
from app_core.storage import load_json, save_json
from app_core.time_utils import (
    data_day_start,
    effective_data_date,
    effective_data_day,
)

TRAIN_DISCLAIMERS = [
    "Tazuna is not liable for failed trainings, depressed horse girls, broken keyboards, lost TP, or emotional damage resulting from following Tazuna's recommendations.",
    "Warning: Recommendations generated by a highly trained AI with absolutely zero accountability.",
    "Past performance does not guarantee future success. Please consult your nearest Tazuna before gambling your run on a 47% training.",
    "Tazuna encourages responsible gambling. If you attempt a 72% training, that's on you.",
    "Tazuna assumes no responsibility for failed trainings, lost runs, broken hearts, or decisions made after hearing 'Eh, it'll probably hit.'",
    "The Umamusume Racing Association and Tracen Academy are not responsible for failed trainings, injuries, bad mood, missing friend supports, or Skill Hint Lv.1.",
    "Results may vary depending on RNG, moon phase, and whether Tazuna likes you today.",
    "Professional horse girl on a closed course. Do not attempt at home.",
    "Any resemblance between these recommendations and good decision making is purely coincidental.",
    "If your run ends because of this command, we recommend blaming RNG instead of the developer.",
    "This recommendation has been approved by approximately 0 certified trainers.",
    "Side effects may include resetting, coping, malding, and posting screenshots on Discord.",
    "Tazuna reserves the right to laugh if the 1% training legitimately happens.",
    "If this recommendation works, it was skill. If it doesn't, it was RNG.",
    "Tazuna flipped a coin, consulted the stars, and confidently guessed.",
    "Not financial advice. Also not training advice.",
    "The odds are made up and the percentages matter. Wait...",
    "Some assembly required. Batteries, motivation, and friendship not included.",
    "This command has a 99.9% satisfaction rate. The remaining 0.1% rolled a 99% training.",
    "By continuing, you agree not to sue Tazuna, Cygames, the developer, or the concept of probability itself.",
    "Warning: Excessive confidence has been shown to reduce training success by approximately absolutely nothing.",
    "Please remember that hindsight has a guaranteed success rate.",
    "Congratulations in advance, or our deepest condolences.",
    "If your horse ends up in the infirmary, we were never here.",
    "This recommendation was determined using advanced mathematics (random.random()).",
    "Consult your doctor if your copium lasts longer than four hours.",
    "No horses were consulted during the making of this recommendation.",
    "Our lawyers advised us to tell you this is 'for entertainment purposes only.'",
    "Failure to follow this advice may result in success. Following it may also result in failure.",
    "Trust the process™.",
]

DISCORD_CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

if os.path.isfile(DISCORD_CONFIG_PATH):
    with open(DISCORD_CONFIG_PATH, encoding="utf-8") as f:
        config = json.load(f)
else:
    config = {}

BOT_OWNER_ID = int(os.environ.get("BOT_OWNER_ID") or config.get("owner_user_id") or 0)
SUPPORT_GUILD_ID = int(
    os.environ.get("TAZUNA_SUPPORT_GUILD_ID")
    or config.get("support_guild_id")
    or 0
)
VERIFICATION_CHANNEL_ID = int(
    os.environ.get("TAZUNA_VERIFICATION_CHANNEL_ID")
    or config.get("verification_channel_id")
    or 0
)
SUPPORT_INVITE_URL = str(
    os.environ.get("TAZUNA_SUPPORT_INVITE_URL")
    or config.get("support_invite_url")
    or ""
).strip()
SUPPORTER_ROLE_ID = int(
    os.environ.get("TAZUNA_SUPPORTER_ROLE_ID")
    or config.get("supporter_role_id")
    or 0
)
SUPPORTER_SHOUTOUT_CHANNEL_ID = int(
    os.environ.get("TAZUNA_SUPPORTER_SHOUTOUT_CHANNEL_ID")
    or config.get("supporter_shoutout_channel_id")
    or 0
)
NOTIFICATION_ROLES_CHANNEL_ID = int(
    os.environ.get("TAZUNA_NOTIFICATION_ROLES_CHANNEL_ID")
    or config.get("notification_roles_channel_id")
    or 0
)
GENERAL_NOTIFICATION_ROLE_ID = int(
    os.environ.get("TAZUNA_GENERAL_NOTIFICATION_ROLE_ID")
    or config.get("general_notification_role_id")
    or 0
)
GAME_NOTIFICATION_ROLE_ID = int(
    os.environ.get("TAZUNA_GAME_NOTIFICATION_ROLE_ID")
    or config.get("game_notification_role_id")
    or 0
)
RUNAWAY_ROLE_ID = int(
    os.environ.get("TAZUNA_RUNAWAY_ROLE_ID")
    or config.get("runaway_role_id")
    or 0
)
FRONT_RUNNER_ROLE_ID = int(
    os.environ.get("TAZUNA_FRONT_RUNNER_ROLE_ID")
    or config.get("front_runner_role_id")
    or 0
)
PACE_CHASER_ROLE_ID = int(
    os.environ.get("TAZUNA_PACE_CHASER_ROLE_ID")
    or config.get("pace_chaser_role_id")
    or 0
)
LATE_SURGER_ROLE_ID = int(
    os.environ.get("TAZUNA_LATE_SURGER_ROLE_ID")
    or config.get("late_surger_role_id")
    or 0
)
END_CLOSER_ROLE_ID = int(
    os.environ.get("TAZUNA_END_CLOSER_ROLE_ID")
    or config.get("end_closer_role_id")
    or 0
)
SUPPORT_NOTIFICATION_MESSAGE_SETTING = "support_notification_roles_message_id"
SUPPORT_RUNNING_STYLE_MESSAGE_SETTING = "support_running_style_message_id"

RUNNING_STYLE_ROLES = (
    ("Runaway", RUNAWAY_ROLE_ID),
    ("Front Runner", FRONT_RUNNER_ROLE_ID),
    ("Pace Chaser", PACE_CHASER_ROLE_ID),
    ("Late Surger", LATE_SURGER_ROLE_ID),
    ("End Closer", END_CLOSER_ROLE_ID),
)


def support_role_configuration_is_complete():
    return all(
        (
            SUPPORT_GUILD_ID,
            NOTIFICATION_ROLES_CHANNEL_ID,
            GENERAL_NOTIFICATION_ROLE_ID,
            GAME_NOTIFICATION_ROLE_ID,
        )
    )


def running_style_role_configuration_is_complete():
    return bool(SUPPORT_GUILD_ID and NOTIFICATION_ROLES_CHANNEL_ID) and all(
        role_id for _role_name, role_id in RUNNING_STYLE_ROLES
    )


def support_server_url():
    if SUPPORT_INVITE_URL:
        return SUPPORT_INVITE_URL
    if SUPPORT_GUILD_ID:
        return f"https://discord.com/channels/{SUPPORT_GUILD_ID}"
    return ""


def get_bot_setting(setting_key):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT setting_value
            FROM bot_settings
            WHERE setting_key = ?
            """,
            (str(setting_key),),
        ).fetchone()
    return None if row is None else str(row["setting_value"])


def set_bot_setting(setting_key, setting_value):
    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO bot_settings (
                setting_key,
                setting_value,
                updated_at,
                updated_by
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT (setting_key)
            DO UPDATE SET
                setting_value = excluded.setting_value,
                updated_at = excluded.updated_at,
                updated_by = excluded.updated_by
            """,
            (
                str(setting_key),
                str(setting_value),
                utc_now_string(),
                int(BOT_OWNER_ID) or None,
            ),
        )

OUTING_ASSET_CONFIG_PATH = os.path.join(BASE_DIR, "outing_assets.json")

if os.path.isfile(OUTING_ASSET_CONFIG_PATH):
    with open(OUTING_ASSET_CONFIG_PATH, encoding="utf-8") as f:
        OUTING_ASSETS = json.load(f)
else:
    OUTING_ASSETS = {}


def apply_outing_thumbnail(embed, asset_key):
    url = str(OUTING_ASSETS.get(asset_key, "")).strip()
    if url:
        embed.set_thumbnail(url=url)


def format_outing_rewards(rewards):
    lines = []
    for item_key, quantity in rewards.items():
        quantity = int(quantity)
        if quantity <= 0:
            continue
        if item_key == "carats":
            lines.append(f"{CARAT_EMOJI} **{quantity:,} Carats**")
        else:
            lines.append(f"• **{format_item_name(item_key)}:** {quantity:,}")
    return "\n".join(lines) or "No reward."


intents = discord.Intents.default()

intents.message_content = True

intents.members = True

bot = discord_commands.Bot(command_prefix="!", intents=intents, help_command=None)
verification_commands_synced = False
startup_races_recovered = False
startup_recovery_lock = asyncio.Lock()
startup_race_cutoff = datetime.now(timezone.utc).isoformat()


def build_notification_role_embed():
    return discord.Embed(
        title="React role",
        description=(
            "To customize what things you want to be notified about, "
            "use the buttons below.\n\n"
            "📣 **Tazuna Updates** — Updates about club management, fan "
            "tracking, quotas, and related tools.\n"
            "🏇 **Race Alerts** — New Legends, raids, and other in-game "
            "content and changes."
        ),
        color=discord.Color.purple(),
    )


class NotificationRoleView(discord.ui.View):
    """Persistent, opt-in official-support-server notification roles."""

    club_access_level = "public"

    def __init__(self):
        super().__init__(timeout=None)

    async def interaction_check(self, interaction):
        if interaction.guild_id != SUPPORT_GUILD_ID:
            await interaction.response.send_message(
                "❌ These notification roles are only available in the "
                "official Tazuna-bot Support Server.",
                ephemeral=True,
            )
            return False
        return True

    async def toggle_role(self, interaction, role_id, role_name):
        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message(
                "❌ Discord could not identify your server membership.",
                ephemeral=True,
            )
            return
        role = interaction.guild.get_role(int(role_id))
        if role is None:
            await interaction.response.send_message(
                f"❌ The **{role_name}** role is not configured correctly.",
                ephemeral=True,
            )
            return
        try:
            if role in member.roles:
                await member.remove_roles(
                    role,
                    reason="Tazuna-bot notification role opt-out",
                )
                action = "removed"
            else:
                await member.add_roles(
                    role,
                    reason="Tazuna-bot notification role opt-in",
                )
                action = "added"
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I need the **Manage Roles** permission, and my role must "
                "be above this notification role.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as error:
            await interaction.response.send_message(
                f"❌ I could not update that role: {error}",
                ephemeral=True,
            )
            return
        if action == "added":
            response = f"✅ Added **{role.name}**."
        else:
            response = f"✅ Removed **{role.name}**."
        await interaction.response.send_message(response, ephemeral=True)

    @discord.ui.button(
        label="Tazuna Updates",
        emoji="📣",
        style=discord.ButtonStyle.primary,
        custom_id="tazuna:support-notification:general",
    )
    async def general_notifications(self, interaction, button):
        await self.toggle_role(
            interaction,
            GENERAL_NOTIFICATION_ROLE_ID,
            "Tazuna Updates",
        )

    @discord.ui.button(
        label="Race Alerts",
        emoji="🏇",
        style=discord.ButtonStyle.primary,
        custom_id="tazuna:support-notification:game",
    )
    async def game_notifications(self, interaction, button):
        await self.toggle_role(
            interaction,
            GAME_NOTIFICATION_ROLE_ID,
            "Race Alerts",
        )


async def get_support_channel(channel_id):
    if not channel_id:
        return None
    channel = bot.get_channel(int(channel_id))
    if channel is not None:
        return channel
    try:
        return await bot.fetch_channel(int(channel_id))
    except discord.HTTPException:
        return None


async def ensure_support_notification_role_message():
    """Create or refresh the single persistent notification-role message."""
    if not support_role_configuration_is_complete():
        return
    channel = await get_support_channel(NOTIFICATION_ROLES_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        print("[SUPPORT ROLES] Notification-role channel is unavailable.")
        return

    embed = build_notification_role_embed()
    existing_message_id = get_bot_setting(SUPPORT_NOTIFICATION_MESSAGE_SETTING)
    if existing_message_id:
        try:
            existing_message = await channel.fetch_message(int(existing_message_id))
            await existing_message.edit(embed=embed, view=NotificationRoleView())
            return
        except (ValueError, discord.NotFound):
            # The configuration remains valid, but the old message was removed.
            pass
        except discord.HTTPException as error:
            print(
                "[SUPPORT ROLES] Could not refresh the notification-role "
                f"message: {type(error).__name__}: {error}"
            )
            return

    try:
        message = await channel.send(
            embed=embed,
            view=NotificationRoleView(),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException as error:
        print(
            "[SUPPORT ROLES] Could not create the notification-role "
            f"message: {type(error).__name__}: {error}"
        )
        return
    set_bot_setting(SUPPORT_NOTIFICATION_MESSAGE_SETTING, message.id)
    print(f"[SUPPORT ROLES] Notification-role message ready: {message.id}")


def build_running_style_role_embed():
    return discord.Embed(
        title="Running Style",
        description="Choose a running style for your Support Server profile.",
        color=discord.Color.purple(),
    )


class RunningStyleRoleView(discord.ui.View):
    """Persistent, exclusive cosmetic running-style roles."""

    club_access_level = "public"

    def __init__(self):
        super().__init__(timeout=None)

    async def interaction_check(self, interaction):
        if interaction.guild_id != SUPPORT_GUILD_ID:
            await interaction.response.send_message(
                "❌ These running-style roles are only available in the "
                "official Tazuna-bot Support Server.",
                ephemeral=True,
            )
            return False
        return True

    async def select_running_style(self, interaction, role_id, role_name):
        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message(
                "❌ Discord could not identify your server membership.",
                ephemeral=True,
            )
            return

        guild = interaction.guild
        selected_role = guild.get_role(int(role_id))
        configured_roles = [
            role
            for _configured_name, configured_role_id in RUNNING_STYLE_ROLES
            if configured_role_id
            if (role := guild.get_role(int(configured_role_id))) is not None
        ]
        if selected_role is None or len(configured_roles) != len(RUNNING_STYLE_ROLES):
            await interaction.response.send_message(
                f"❌ The **{role_name}** role is not configured correctly.",
                ephemeral=True,
            )
            return

        current_styles = [role for role in configured_roles if role in member.roles]
        try:
            if selected_role in current_styles:
                await member.remove_roles(
                    *current_styles,
                    reason="Tazuna-bot running-style role removed",
                )
                response = f"✅ Removed **{selected_role.name}**."
            elif current_styles:
                old_names = ", ".join(f"**{role.name}**" for role in current_styles)
                await member.remove_roles(
                    *current_styles,
                    reason="Tazuna-bot running-style role switched",
                )
                await member.add_roles(
                    selected_role,
                    reason="Tazuna-bot running-style role switched",
                )
                response = (
                    f"✅ Switched from {old_names} to **{selected_role.name}**."
                )
            else:
                await member.add_roles(
                    selected_role,
                    reason="Tazuna-bot running-style role added",
                )
                response = f"✅ Added **{selected_role.name}**."
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I need the **Manage Roles** permission, and my role must "
                "be above these running-style roles.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as error:
            await interaction.response.send_message(
                f"❌ I could not update that role: {error}",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(response, ephemeral=True)

    @discord.ui.button(
        label="Runaway",
        emoji="🏃",
        style=discord.ButtonStyle.secondary,
        custom_id="tazuna:support-running-style:runaway",
    )
    async def runaway(self, interaction, button):
        await self.select_running_style(interaction, RUNAWAY_ROLE_ID, "Runaway")

    @discord.ui.button(
        label="Front Runner",
        emoji="🏃",
        style=discord.ButtonStyle.secondary,
        custom_id="tazuna:support-running-style:front-runner",
    )
    async def front_runner(self, interaction, button):
        await self.select_running_style(
            interaction,
            FRONT_RUNNER_ROLE_ID,
            "Front Runner",
        )

    @discord.ui.button(
        label="Pace Chaser",
        emoji="🏃",
        style=discord.ButtonStyle.secondary,
        custom_id="tazuna:support-running-style:pace-chaser",
    )
    async def pace_chaser(self, interaction, button):
        await self.select_running_style(
            interaction,
            PACE_CHASER_ROLE_ID,
            "Pace Chaser",
        )

    @discord.ui.button(
        label="Late Surger",
        emoji="🏃",
        style=discord.ButtonStyle.secondary,
        custom_id="tazuna:support-running-style:late-surger",
    )
    async def late_surger(self, interaction, button):
        await self.select_running_style(
            interaction,
            LATE_SURGER_ROLE_ID,
            "Late Surger",
        )

    @discord.ui.button(
        label="End Closer",
        emoji="🏃",
        style=discord.ButtonStyle.secondary,
        custom_id="tazuna:support-running-style:end-closer",
    )
    async def end_closer(self, interaction, button):
        await self.select_running_style(
            interaction,
            END_CLOSER_ROLE_ID,
            "End Closer",
        )


async def ensure_running_style_role_message():
    """Create or refresh the single persistent running-style role message."""
    if not running_style_role_configuration_is_complete():
        return
    channel = await get_support_channel(NOTIFICATION_ROLES_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        print("[SUPPORT ROLES] Running-style channel is unavailable.")
        return

    embed = build_running_style_role_embed()
    existing_message_id = get_bot_setting(SUPPORT_RUNNING_STYLE_MESSAGE_SETTING)
    if existing_message_id:
        try:
            existing_message = await channel.fetch_message(int(existing_message_id))
            await existing_message.edit(embed=embed, view=RunningStyleRoleView())
            return
        except (ValueError, discord.NotFound):
            pass
        except discord.HTTPException as error:
            print(
                "[SUPPORT ROLES] Could not refresh the running-style "
                f"message: {type(error).__name__}: {error}"
            )
            return

    try:
        message = await channel.send(
            embed=embed,
            view=RunningStyleRoleView(),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException as error:
        print(
            "[SUPPORT ROLES] Could not create the running-style "
            f"message: {type(error).__name__}: {error}"
        )
        return
    set_bot_setting(SUPPORT_RUNNING_STYLE_MESSAGE_SETTING, message.id)
    print(f"[SUPPORT ROLES] Running-style message ready: {message.id}")


async def announce_new_supporter(member):
    if (
        member.bot
        or member.guild.id != SUPPORT_GUILD_ID
        or SUPPORTER_SHOUTOUT_CHANNEL_ID <= 0
    ):
        return
    channel = await get_support_channel(SUPPORTER_SHOUTOUT_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        print("[SUPPORTER] Shoutout channel is unavailable.")
        return
    safe_name = discord.utils.escape_markdown(member.display_name)
    embed = discord.Embed(
        title="🎉 New Tazuna Supporter",
        description=(
            f"Thank you, **{safe_name}**, for supporting Tazuna-bot!\n"
            "Your support helps keep the bot online and growing. 🏇"
        ),
        color=discord.Color.gold(),
    )
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException as error:
        print(
            "[SUPPORTER] Shoutout delivery failed: "
            f"{type(error).__name__}: {error}"
        )


async def phase8_setup_hook():
    if support_role_configuration_is_complete():
        bot.add_view(NotificationRoleView())
    if running_style_role_configuration_is_complete():
        bot.add_view(RunningStyleRoleView())
    await health_server.start()


bot.setup_hook = phase8_setup_hook

PUBLIC_COMMANDS = {"commands", "donate", "help"}
# A club may keep these in the same channel as club management, or select a
# dedicated game chat. Help is intentionally accepted in either channel.
GAME_COMMANDS = frozenset(
    {
        "accept", "banners", "cancelchallenge", "challenge", "decline",
        "economylog", "equipitem", "equipsupport", "equiptitle",
        "equiptrainee", "gacha", "gameprofile", "inventory", "items",
        "legend", "outing", "practice", "pull", "raid", "season",
        "selector", "standings", "starunlock", "supportinfo", "team",
        "titles", "train", "uncap", "unequipitem", "unequipsupport",
        "unequiptrainee",
    }
)
# The official Support Server is intentionally not a second general-purpose
# bot installation. Add a name here only when a *prefix command itself* is
# exclusively part of Support Server operations. Its current helper surface is
# implemented through the guild-only /verify command and persistent role views,
# so no prefix commands are allowed there.
SUPPORT_SERVER_PREFIX_COMMANDS = frozenset()
BOT_OWNER_SETUP_COMMANDS = {
    "clubapplication",
    "clubconfigure",
    "clubpolicy",
    "clubverifydecision",
}


def support_server_prefix_command_is_allowed(message):
    """Return whether a prefix command is an intentional Support Server helper.

    The official Support Server is not a club installation.  It hosts the
    verification interaction and community role panels, so ordinary game and
    club commands must not produce errors or accidentally expose a second
    command surface there.  We deliberately silence those commands *before*
    discord.py dispatches them, rather than relying on a failed command check
    that would send an access-denied response.
    """
    if getattr(getattr(message, "guild", None), "id", None) != SUPPORT_GUILD_ID:
        return True

    content = str(getattr(message, "content", "") or "").strip()
    if not content.startswith("!"):
        return True

    parts = content[1:].split()
    if not parts:
        return True
    command_name = parts[0].lower()
    return command_name in SUPPORT_SERVER_PREFIX_COMMANDS


def context_for_command(ctx, require_active=False):
    context = getattr(ctx, "club_context", None)
    if context is not None:
        return context
    guild_id = getattr(getattr(ctx, "guild", None), "id", None)
    if guild_id is None:
        return None
    if require_active:
        context = require_active_club_context(guild_id)
    else:
        context = get_club_context(guild_id)
    if context is not None:
        ctx.club_context = context
    return context


def command_permission_level(ctx):
    context = context_for_command(ctx)
    if context is None:
        return PermissionLevel.PUBLIC
    member_role_ids = [role.id for role in getattr(ctx.author, "roles", ())]
    guild_role_ids = [role.id for role in getattr(ctx.guild, "roles", ())]
    return permission_level(
        context,
        ctx.author.id,
        member_role_ids=member_role_ids,
        guild_role_ids=guild_role_ids,
        bot_owner_id=BOT_OWNER_ID,
    )


def is_officer(ctx):
    return command_permission_level(ctx) >= PermissionLevel.OFFICER


def is_verified_club_owner(ctx):
    return command_permission_level(ctx) >= PermissionLevel.CLUB_OWNER


def is_bot_channel(ctx):
    command_name = getattr(getattr(ctx, "command", None), "name", None)
    if (
        command_name in BOT_OWNER_SETUP_COMMANDS
        and BOT_OWNER_ID > 0
        and int(ctx.author.id) == BOT_OWNER_ID
    ):
        return True
    context = context_for_command(ctx)
    if context is None:
        return command_name in PUBLIC_COMMANDS
    allowed_channel_ids = command_channel_ids(context, command_name)
    return (
        allowed_channel_ids is None
        or str(getattr(ctx.channel, "id", "")) in allowed_channel_ids
    )


def command_channel_ids(context, command_name):
    """Return channel IDs, or ``None`` when that command category is open."""
    club_channel_id = context.bot_channel_id
    game_channel_id = context.game_channel_id
    if command_name in PUBLIC_COMMANDS:
        if club_channel_id is None or game_channel_id is None:
            return None
        return {
            channel_id
            for channel_id in (club_channel_id, game_channel_id)
            if channel_id is not None
        }
    target = game_channel_id if command_name in GAME_COMMANDS else club_channel_id
    return None if target is None else {str(target)}


def command_channel_label(command_name):
    if command_name in PUBLIC_COMMANDS:
        return "club-command or game-command channel"
    if command_name in GAME_COMMANDS:
        return "game-command channel"
    return "club-command channel"


def get_installation_channel(context, field_name):
    if context is None:
        return None
    raw_channel_id = context.channel_id(field_name)
    try:
        channel = bot.get_channel(int(raw_channel_id))
    except (TypeError, ValueError):
        return None
    channel_guild_id = getattr(getattr(channel, "guild", None), "id", None)
    if str(channel_guild_id) != context.guild_id:
        return None
    return channel


def get_ura_league_channel(ctx):
    context = context_for_command(ctx)
    return get_installation_channel(context, "ura_league_channel_id")


def ura_league_is_enabled(ctx):
    return get_ura_league_channel(ctx) is not None


def validate_discord_installation(context):
    try:
        guild = bot.get_guild(int(context.guild_id))
    except (TypeError, ValueError):
        guild = None
    if guild is None:
        return ["The configured Discord server is unavailable to the bot."]

    role_guild_ids = {str(role.id): str(guild.id) for role in guild.roles}
    channel_guild_ids = {}
    for field_name in (
        "bot_channel_id",
        "game_channel_id",
        "weekly_channel_id",
        "monthly_channel_id",
        "member_status_channel_id",
        "ura_league_channel_id",
    ):
        raw_channel_id = context.channel_id(field_name)
        try:
            channel = bot.get_channel(int(raw_channel_id))
        except (TypeError, ValueError):
            channel = None
        if channel is not None:
            channel_guild_id = getattr(getattr(channel, "guild", None), "id", None)
            channel_guild_ids[str(channel.id)] = str(channel_guild_id)

    issues = validate_installation_bindings(
        context,
        guild.id,
        role_guild_ids=role_guild_ids,
        channel_guild_ids=channel_guild_ids,
    )
    bot_member = guild.me
    if bot_member is None:
        issues.append("The bot could not resolve its Discord server membership.")
        return issues
    for field_name in (
        "bot_channel_id",
        "game_channel_id",
        "weekly_channel_id",
        "monthly_channel_id",
        "member_status_channel_id",
        "ura_league_channel_id",
    ):
        channel = get_installation_channel(context, field_name)
        if channel is None:
            continue
        permissions = channel.permissions_for(bot_member)
        missing = [
            label
            for attribute, label in (
                ("view_channel", "View Channel"),
                ("send_messages", "Send Messages"),
                ("embed_links", "Embed Links"),
                ("attach_files", "Attach Files"),
                ("read_message_history", "Read Message History"),
            )
            if not getattr(permissions, attribute, False)
        ]
        if missing:
            issues.append(
                f"{field_name} is missing bot permissions: {', '.join(missing)}."
            )
    return issues


def verification_guild_is_available(application):
    """Check the intended guild binding without requiring later configuration."""
    try:
        guild = bot.get_guild(int(application["intended_guild_id"]))
    except (KeyError, TypeError, ValueError):
        return False
    if guild is None or guild.me is None:
        return False
    context = get_club_context(guild.id)
    if context is None:
        return False
    return (
        int(context.club_id) == int(application["club_id"])
        and int(context.installation_id) == int(application["installation_id"])
        and str(context.guild_id) == str(application["intended_guild_id"])
    )


def initialize_member_status_tracking():
    """Phase 4 membership delivery state is initialized by migrations."""
    return None


def reconcile_synced_club_memberships(context=None):
    if context is None:
        context = get_single_active_club_context()
    if context is None:
        raise RuntimeError("No active club installation is available.")
    members_db = load_club_members(context.club_id)
    return reconcile_club_memberships(context, members_db)


def get_single_active_club_context():
    active_contexts = [
        context
        for context in list_club_contexts()
        if context.club_status in {"active", "ownership_review"}
        and context.installation_status in {"active", "ownership_review"}
    ]
    if len(active_contexts) != 1:
        return None
    return active_contexts[0]


async def send_member_status_embed(
    embed,
    context=None,
    guild=None,
    *,
    return_message=False,
):
    if context is None and guild is not None:
        context = get_club_context(guild.id)
    # The one-active-club fallback exists only for legacy/system work that has
    # no originating guild.  A Discord member event must never fall through to
    # an unrelated club merely because it is the only active installation.
    if context is None and guild is None:
        context = get_single_active_club_context()
    if (
        context is None
        or context.club_status not in {"active", "ownership_review"}
        or context.installation_status not in {"active", "ownership_review"}
    ):
        return False
    channel = get_installation_channel(context, "member_status_channel_id")
    if channel is None:
        return False
    if guild is not None:
        channel_guild_id = getattr(getattr(channel, "guild", None), "id", None)
        if channel_guild_id != guild.id:
            return False
    try:
        message = await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException as error:
        print(f"[MEMBER STATUS] Announcement failed: {error}")
        return False
    return message if return_message else True


membership_notice_lock = asyncio.Lock()


async def announce_club_member_status_changes(context=None):
    async with membership_notice_lock:
        await _announce_club_member_status_changes(context)


async def _announce_club_member_status_changes(context=None):
    contexts = [context] if context is not None else [
        candidate
        for candidate in await asyncio.to_thread(list_club_contexts)
        if candidate.club_status in {"active", "ownership_review"}
        and candidate.installation_status in {"active", "ownership_review"}
    ]
    event_styles = {
        "joined": (
            "🎓 In-Game Club Join",
            "joined the club in-game.",
            discord.Color.green(),
        ),
        "rejoined": (
            "🔄 In-Game Club Rejoin",
            "rejoined the club in-game.",
            discord.Color.blue(),
        ),
        "left": (
            "👋 In-Game Club Leave",
            "left the club in-game.",
            discord.Color.red(),
        ),
    }
    for current_context in contexts:
        events = await asyncio.to_thread(claim_membership_events, current_context.club_id)
        for event in events:
            title, action, color = event_styles[event["event_type"]]
            safe_name = discord.utils.escape_markdown(event["name"])
            embed = discord.Embed(
                title=title,
                description=f"**{safe_name}** {action}",
                color=color,
            )
            embed.set_footer(text=f"Viewer ID: {event['viewer_id']}")
            message = await send_member_status_embed(
                embed,
                context=current_context,
                return_message=True,
            )
            if message:
                await asyncio.to_thread(
                    complete_membership_event_delivery,
                    event["membership_event_id"],
                    event["claim_token"],
                    channel_id=message.channel.id,
                    message_id=message.id,
                )
            else:
                await asyncio.to_thread(
                    release_membership_event_delivery,
                    event["membership_event_id"],
                    event["claim_token"],
                )


async def announce_discord_member_change(member, joined):
    if member.bot or await asyncio.to_thread(maintenance_is_enabled):
        return
    context = get_club_context(member.guild.id)
    if context is None:
        # The official Support Server and any unverified server are not club
        # installations.  Their joins/leaves do not belong in a club's
        # member-status channel.
        return
    safe_name = discord.utils.escape_markdown(member.display_name)
    if joined:
        title = "📥 Discord Member Join"
        action = "joined the Discord server."
        color = discord.Color.green()
    else:
        title = "📤 Discord Member Leave"
        action = "left the Discord server."
        color = discord.Color.red()
    embed = discord.Embed(
        title=title,
        description=f"**{safe_name}** {action}",
        color=color,
    )
    embed.set_footer(text=f"Discord User ID: {member.id}")
    await send_member_status_embed(embed, context=context, guild=member.guild)


def find_player(player_reference, members_db):
    """Find a club member by in-game name or exact Viewer ID."""
    normalized_reference = str(player_reference or "").strip()
    if not normalized_reference:
        return (None, None)

    # Viewer IDs are stable while in-game names can be renamed. Check the
    # exact roster key first, then preserve the existing case-insensitive
    # name lookup for ordinary use.
    player = members_db.get(normalized_reference)
    if player is not None:
        return (normalized_reference, player)

    for viewer_id, player in members_db.items():
        if player["name"].lower() == normalized_reference.lower():
            return (viewer_id, player)
    return (None, None)


def find_player_with_remaining_text(command_text, members_db):
    raw_text = command_text.strip()
    normalized_text = raw_text.lower()
    if not raw_text:
        return (None, None, None)

    viewer_id, separator, remaining_text = raw_text.partition(" ")
    player = members_db.get(viewer_id)
    if player is not None:
        return (viewer_id, player, remaining_text.strip())

    matches = []
    for viewer_id, player in members_db.items():
        player_name = player.get("name", "").strip()
        if not player_name:
            continue
        normalized_name = player_name.lower()
        if normalized_text == normalized_name:
            matches.append((len(player_name), viewer_id, player, ""))
        elif normalized_text.startswith(normalized_name + " "):
            remaining_text = command_text[len(player_name) :].strip()
            matches.append((len(player_name), viewer_id, player, remaining_text))
    if not matches:
        return (None, None, None)
    matches.sort(key=lambda match: match[0], reverse=True)
    _, viewer_id, player, remaining_text = matches[0]
    return (viewer_id, player, remaining_text)


def format_player_mentions(guild, players):
    result = []
    for player in players:
        player_name = player["name"]
        member = discord.utils.find(
            lambda m: (
                (m.nick and m.nick.lower() == player_name.lower())
                or (m.name.lower() == player_name.lower())
            ),
            guild.members,
        )
        if member:
            result.append(member.mention)
        else:
            result.append(player_name)
    return "\n".join(result)


def get_rank_tier(rank):
    if rank <= 10:
        return "SS"
    elif rank <= 50:
        return "S+"
    elif rank <= 100:
        return "S"
    elif rank <= 500:
        return "A+"
    elif rank <= 1000:
        return "A"
    elif rank <= 3000:
        return "B+"
    elif rank <= 5000:
        return "B"
    elif rank <= 7000:
        return "C+"
    elif rank <= 10000:
        return "C"
    return "D+"


def get_rank_sync_interval_minutes(rank):
    try:
        rank = int(rank)
    except (TypeError, ValueError):
        return 30
    if rank <= 100:
        return 5
    if rank <= 1000:
        return 10
    if rank <= 5000:
        return 20
    return 30


def set_uma_moe_footer(embed, prefix=None):
    text = UMA_MOE_ATTRIBUTION
    if prefix:
        text = f"{prefix} • {text}"
    embed.set_footer(text=text)
    return embed


def get_player_name(viewer_id, members_db):
    if not viewer_id:
        return "None"
    player = members_db.get(str(viewer_id), {})
    return player.get("name", f"Unknown ({viewer_id})")


def normalize_match_name(value):
    value = str(value or "").strip().lower()
    value = re.sub(r"[\W_]+", "", value, flags=re.UNICODE)
    return value


def get_name_match_score(first_name, second_name):
    first = normalize_match_name(first_name)
    second = normalize_match_name(second_name)
    if not first or not second:
        return 0.0
    return SequenceMatcher(None, first, second).ratio()


def get_member_best_match_score(club_player_name, member):
    candidate_names = {member.display_name, member.name}
    if member.global_name:
        candidate_names.add(member.global_name)
    return max(
        get_name_match_score(club_player_name, candidate_name)
        for candidate_name in candidate_names
    )


def find_best_discord_matches(guild, club_player_name, excluded_user_ids=None):
    excluded_user_ids = {int(user_id) for user_id in (excluded_user_ids or set())}
    scored_members = []
    for member in guild.members:
        if member.bot:
            continue
        if member.id in excluded_user_ids:
            continue
        score = get_member_best_match_score(club_player_name, member)
        scored_members.append((score, member))
    if not scored_members:
        return []
    highest_score = max(score for score, member in scored_members)
    #
    # Prevent completely unrelated names
    # from being suggested.
    #
    if highest_score < 0.60:
        return []
    return [
        member
        for score, member in scored_members
        if abs(score - highest_score) < 0.000001
    ]


def get_latest_club_history_data(club_id):
    history = load_club_history(int(club_id))
    if not history:
        return None, None
    month_key = sorted(history)[-1]
    return month_key, history[month_key]


def get_previous_club_history_data(club_id):
    history = load_club_history(int(club_id))
    if len(history) < 2:
        return None, None
    month_key = sorted(history)[-2]
    return month_key, history[month_key]


def get_player_best_club_month(viewer_id, club_id):
    best_fans = 0
    best_month = None
    for month_key, history_data in load_club_history(int(club_id)).items():
        for member in history_data.get("members", []):
            if str(member.get("viewer_id")) != str(viewer_id):
                continue
            valid = [
                value
                for value in member.get("daily_fans", [])
                if isinstance(value, int) and value > 0
            ]
            monthly_gain = 0 if len(valid) < 2 else max(0, valid[-1] - valid[0])
            if monthly_gain > best_fans:
                best_fans = monthly_gain
                best_month = month_key
            break
    return best_fans, best_month


def get_player_history(viewer_id, history_db):
    for member in history_db.get("members", []):
        if str(member.get("viewer_id")) == str(viewer_id):
            return member
    return None


def get_valid_fans(daily_fans):
    return [x for x in daily_fans if x > 0]


def get_valid_days(daily_fans):
    return [value for value in daily_fans if (isinstance(value, int) and value > 0)]


def calculate_gains(daily_fans, viewer_id, history_db):
    positive_indexes = [
        index
        for index, value in enumerate(daily_fans)
        if (isinstance(value, int) and value > 0)
    ]
    if not positive_indexes:
        return {"today": 0, "week": 0, "month": 0}
    latest_index = positive_indexes[-1]
    current_value = int(daily_fans[latest_index])
    #
    # TODAY
    #
    # Gain from the previous valid checkpoint
    # to the current live checkpoint.
    #
    previous_indexes = [index for index in positive_indexes if index < latest_index]
    if previous_indexes:
        previous_value = int(daily_fans[previous_indexes[-1]])
        today_gain = max(0, current_value - previous_value)
    else:
        today_gain = 0
    #
    # THIS WEEK
    #
    if latest_index <= 7:
        week_start_index = 0
    elif latest_index <= 14:
        week_start_index = 7
    elif latest_index <= 21:
        week_start_index = 14
    elif latest_index <= 28:
        week_start_index = 21
    else:
        #
        # Days 29–31 are outside quota weeks.
        # Treat their displayed week gain as zero.
        #
        week_start_index = None
    if week_start_index is None:
        week_gain = 0
    else:
        start_value = daily_fans[week_start_index]
        if not isinstance(start_value, int) or start_value <= 0:
            start_value = None
            for index in range(week_start_index, latest_index + 1):
                value = daily_fans[index]
                if isinstance(value, int) and value > 0:
                    start_value = value
                    break
        week_gain = (
            max(0, current_value - start_value) if start_value is not None else 0
        )
    #
    # THIS MONTH
    #
    first_positive_value = int(daily_fans[positive_indexes[0]])
    month_gain = max(0, current_value - first_positive_value)
    return {"today": today_gain, "week": week_gain, "month": month_gain}


def get_current_quota_week(*, week5_enabled=False):
    current_day = effective_data_day()
    data_date = effective_data_date()
    days_in_month = calendar.monthrange(data_date.year, data_date.month)[1]
    week_number = week_number_for_day(
        current_day,
        days_in_month=days_in_month,
        week5_enabled=week5_enabled,
    )
    if week_number is None:
        return None, None
    return week_number, (week_number - 1) * 7


def get_quota_countdown(*, week5_enabled=False):
    data_date = effective_data_date()
    days_in_month = calendar.monthrange(
        data_date.year,
        data_date.month,
    )[1]
    cycle_week = ((data_date.day - 1) // 7) + 1

    if cycle_week <= 3:
        final_day = min(cycle_week * 7, days_in_month)
        next_period_date = (
            data_date.replace(day=final_day)
            + timedelta(days=1)
        )
        next_period_name = f"Week {cycle_week + 1}"
    elif cycle_week == 4 and week5_enabled and days_in_month > 28:
        next_period_date = data_date.replace(day=29)
        next_period_name = "Week 5"
    else:
        next_period_date = (
            data_date.replace(day=days_in_month)
            + timedelta(days=1)
        )
        next_period_name = "Next Month"

    expiry_timestamp = int(
        data_day_start(next_period_date).timestamp()
    )
    return next_period_name, expiry_timestamp


def calculate_current_week_gain(daily_fans, week_start_index):
    if week_start_index is None or week_start_index >= len(daily_fans):
        return 0
    current_day = effective_data_day()
    latest_index = min(current_day, len(daily_fans) - 1)
    start_value = daily_fans[week_start_index]
    # Find the latest recorded cumulative value.
    end_value = None
    for index in range(latest_index, week_start_index - 1, -1):
        value = daily_fans[index]
        if isinstance(value, int) and value > 0:
            end_value = value
            break
    if end_value is None:
        return 0
    # A new member may not have data at the week's
    # normal starting checkpoint.
    if not isinstance(start_value, int) or start_value <= 0:
        start_value = None
        for index in range(week_start_index, latest_index + 1):
            value = daily_fans[index]
            if isinstance(value, int) and value > 0:
                start_value = value
                break
    if start_value is None:
        return 0
    return max(0, end_value - start_value)


def format_grouped_economy_transaction(transaction):
    amount = int(transaction["amount"])
    sign = "+" if amount > 0 else ""
    if transaction["is_gacha_pull"]:
        reason = f"{transaction['base_reason']} — {transaction['pull_count']:,} pulls"
    else:
        reason = transaction["reason"]
    created_at = transaction.get("created_at")
    if created_at:
        date_text = str(created_at)[:10]
        return f"`{sign}{amount:,}` {reason}\n└ {date_text}"
    return f"`{sign}{amount:,}` {reason}"


def make_progress_bar(current, target, length=12):
    if target <= 0:
        return "No target"
    ratio = current / target
    ratio = max(0, ratio)
    filled = min(length, int(ratio * length))
    empty = length - filled
    if ratio >= 1:
        return "✨" + "🟩" * length + "✨"
    if ratio >= 0.9:
        return "🟨" * filled + "⬛" * empty
    if ratio < 0.2:
        return "🟥" * filled + "⬛" * empty
    return "🟦" * filled + "⬛" * empty


def parse_graph_players(raw_text, members_db):
    if not raw_text:
        return []
    remaining = raw_text.strip()
    selected = []
    player_names = sorted(
        [
            player.get("name", "")
            for player in members_db.values()
            if player.get("name")
        ],
        key=len,
        reverse=True,
    )
    while remaining:
        viewer_id, separator, _ = remaining.partition(" ")
        player = members_db.get(viewer_id)
        if player is not None:
            selected.append(player.get("name", viewer_id))
            remaining = remaining[len(viewer_id) :].strip()
            continue

        matched_name = None
        for player_name in player_names:
            if remaining.lower() == player_name.lower() or remaining.lower().startswith(
                player_name.lower() + " "
            ):
                matched_name = player_name
                break
        if not matched_name:
            return None
        selected.append(matched_name)
        remaining = remaining[len(matched_name) :].strip()
    return selected


def create_member_graph(history_data, members_db, month_key, selected_names=None):
    selected_names = selected_names or []
    active_ids = {
        viewer_id
        for viewer_id, player in members_db.items()
        if (player.get("status", "").lower() != "left")
    }
    graph_players = []
    for member in history_data.get("members", []):
        viewer_id = str(member.get("viewer_id"))
        player_name = member.get("trainer_name", "Unknown")
        if viewer_id not in active_ids:
            continue
        if selected_names and player_name.lower() not in {
            name.lower() for name in selected_names
        }:
            continue
        daily_fans = member.get("daily_fans", [])
        if not daily_fans:
            continue
        year, month_number = map(int, month_key.split("-"))
        days_in_month = calendar.monthrange(year, month_number)[1]
        if len(daily_fans) < 2:
            continue
        starting_value = daily_fans[0]
        # Normal members should have their starting
        # cumulative fan total stored at index 0.
        if not isinstance(starting_value, int) or starting_value <= 0:
            # Handle players who joined after Day 0.
            starting_index = None
            starting_value = None
            for index in range(1, min(days_in_month + 1, len(daily_fans))):
                value = daily_fans[index]
                if isinstance(value, int) and value > 0:
                    starting_index = index
                    starting_value = value
                    break
            if starting_value is None:
                continue
        else:
            starting_index = 0
        gains = []
        # Index 1 represents Day 1.
        # Index 2 represents Day 2, and so on.
        for day in range(1, days_in_month + 1):
            if day >= len(daily_fans):
                gains.append(None)
                continue
            value = daily_fans[day]
            if not isinstance(value, int) or value <= 0 or day < starting_index:
                gains.append(None)
                continue
            gains.append(value - starting_value)
        graph_players.append((player_name, gains))
    if not graph_players:
        return None, []
    figure_width = 16
    figure_height = 9
    fig, ax = plt.subplots(figsize=(figure_width, figure_height))
    fig.patch.set_facecolor("#111111")
    ax.set_facecolor("#181818")
    single_player = len(graph_players) == 1
    latest_values = []
    for player_name, gains in graph_players:
        x_values = []
        y_values = []
        for day, gain in enumerate(gains, start=1):
            if gain is None:
                continue
            x_values.append(day)
            y_values.append(gain)
        if not x_values:
            continue
        line_width = 4 if single_player else 1.8
        marker = "o" if single_player else None
        ax.plot(
            x_values,
            y_values,
            label=player_name,
            linewidth=line_width,
            marker=marker,
            markersize=5,
        )
        latest_values.append((player_name, y_values[-1]))
    year, month_number = map(int, month_key.split("-"))
    days_in_month = calendar.monthrange(year, month_number)[1]
    shown_days = list(range(1, days_in_month + 1))
    ax.set_xticks(shown_days)
    ax.set_xticklabels(
        [f"{day:02d}.{month_number:02d}" for day in shown_days], rotation=0
    )
    ax.set_xlim(1, days_in_month)
    ax.yaxis.set_major_formatter(
        ticker.FuncFormatter(
            lambda value, position: "0" if value == 0 else f"{value / 1_000_000:.0f}M"
        )
    )
    ax.grid(True, alpha=0.18)
    ax.tick_params(colors="#dddddd")
    for spine in ax.spines.values():
        spine.set_color("#333333")
    ax.set_title(
        f"Member Progression — {month_key}",
        color="white",
        fontsize=20,
        fontweight="bold",
        loc="left",
        pad=20,
    )
    ax.set_ylabel("Fan Gain", color="#dddddd")
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.12),
        ncol=4,
        frameon=False,
        labelcolor="white",
    )
    plt.tight_layout()
    temp_file = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    temp_path = temp_file.name
    temp_file.close()
    fig.savefig(temp_path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    latest_values.sort(key=lambda item: item[1], reverse=True)
    return (temp_path, latest_values)


def format_gacha_featured_cards(session):
    featured_cards = session.get_featured_high_rarity_cards()
    if not featured_cards:
        return f"No featured {session.high_rarity_label} cards."
    return "\n".join(f"🌟 **{card['display_name']}**" for card in featured_cards)


def build_gacha_embed(session):
    statistics = session.get_statistics()
    latest_results = session.format_latest_results()
    high_rarity_collection = session.format_high_rarity_collection()
    embed = discord.Embed(
        title=(
            f"{BANNER_EMOJI} "
            f"{session.type_label} Gacha — "
            f"Banner #{session.banner_number}"
        ),
        description=(
            f"### Featured "
            f"{session.high_rarity_label}\n"
            f"{format_gacha_featured_cards(session)}\n\n"
            "Use the buttons below to draw.\n"
            "🌟 marks a featured pickup."
        ),
        color=discord.Color.gold(),
    )
    embed.add_field(
        name=(f"{CARAT_EMOJI} Carats Spent"),
        value=(f"**{statistics['carats_spent']:,}**\n"),
        inline=True,
    )
    embed.add_field(
        name="Pulls This Session",
        value=(f"**{statistics['total_pulls']:,}**"),
        inline=True,
    )
    embed.add_field(
        name="Exchange Points",
        value=(f"**{statistics['exchange_points']:,}/200**"),
        inline=True,
    )
    embed.add_field(
        name=(f"{statistics['high_rarity_label']} This Session"),
        value=(f"**{statistics['high_rarity_count']:,}**"),
        inline=True,
    )
    embed.add_field(
        name=(
            f"{TRAINEES_EMOJI if session.gacha_type == 'trainee' else SUPPORT_CARDS_EMOJI} "
            "Latest Results"
        ),
        value=latest_results[:1024],
        inline=False,
    )
    embed.add_field(
        name=(
            f"{'⭐⭐⭐' if session.gacha_type == 'trainee' else SSR_EMOJI} Collection"
        ),
        value=high_rarity_collection[:1024],
        inline=False,
    )
    embed.set_footer(
        text=("Each pull costs 150 carats • Draw 10 guarantees 2★/SR or higher")
    )
    return embed


def get_numbered_banners_newest_first(gacha_type):
    banners = get_numbered_banners(gacha_type)
    return list(reversed(banners))


def get_banner_pickup_names(banner, gacha_type, card_lookup):
    pickup_names = []
    seen_ids = set()
    for pickup in banner.get("pickups", []):
        if not isinstance(pickup, (list, tuple)) or not pickup:
            continue
        if len(pickup) >= 3 and not bool(pickup[2]):
            continue
        try:
            card_id = int(pickup[0])
        except (TypeError, ValueError):
            continue
        if card_id in seen_ids:
            continue
        seen_ids.add(card_id)
        card_data = card_lookup.get(card_id)
        if not card_data:
            pickup_names.append(f"Unknown card ({card_id})")
            continue
        pickup_names.append(card_data.get("display_name", f"Unknown card ({card_id})"))
    if not pickup_names:
        return ["No featured pickup"]
    return pickup_names


def get_selector_config(selector_type):
    selector_type = str(selector_type).strip().lower()
    aliases = {
        "trainee": "trainee",
        "trainees": "trainee",
        "support": "support",
        "supports": "support",
    }
    selector_type = aliases.get(selector_type)
    if selector_type is None:
        raise ValueError("Selector type must be `trainee` or `support`.")
    if selector_type == "trainee":
        return {
            "gacha_type": "trainee",
            "item_key": "three_star_selector_tickets",
            "emoji": THREE_STAR_SELECTOR_EMOJI,
            "ticket_name": "3★ Trainee Selector Ticket",
            "reward_name": "3★ trainee",
            "selection_name": "trainee",
        }
    return {
        "gacha_type": "support",
        "item_key": "ssr_selector_tickets",
        "emoji": SSR_SELECTOR_EMOJI,
        "ticket_name": "SSR Support Selector Ticket",
        "reward_name": "SSR support card",
        "selection_name": "support card",
    }


def get_selector_choices(selector_type):
    config_data = get_selector_config(selector_type)
    gacha_type = config_data["gacha_type"]
    #
    # None means the current/latest banner.
    # Your latest banners contain all currently
    # gacha-obtainable cards for that category.
    #
    banner = get_banner(gacha_type, None)
    if not banner:
        raise ValueError(f"No current {gacha_type} banner exists.")
    pool = build_weighted_pool(banner, gacha_type)
    #
    # Both trainee 3★ and support SSR use rarity 3.
    #
    choices_by_id = {}
    for card in pool:
        if int(card.get("rarity", 0)) != 3:
            continue
        card_id = int(card["id"])
        choices_by_id[card_id] = dict(card)
    choices = list(choices_by_id.values())
    #
    # Newest first.
    #
    choices.sort(key=lambda card: int(card["id"]), reverse=True)
    return choices


def use_selector_ticket(user_id, selector_type, selected_card):
    user_id = int(user_id)
    config_data = get_selector_config(selector_type)
    item_key = config_data["item_key"]
    gacha_type = config_data["gacha_type"]
    card_id = int(selected_card["id"])
    rarity = int(selected_card.get("rarity", 3))
    now = utc_now_string()
    with database_connection() as connection:
        #
        # Recheck the ticket inside the same transaction
        # so double clicks cannot create free cards.
        #
        item_row = connection.execute(
            """
            SELECT quantity
            FROM items
            WHERE
                user_id = ?
                AND item_key = ?
            """,
            (user_id, item_key),
        ).fetchone()
        quantity = int(item_row["quantity"]) if item_row is not None else 0
        if quantity <= 0:
            raise ValueError(f"You do not own a {config_data['ticket_name']}.")
        connection.execute(
            """
            UPDATE items
            SET
                quantity = quantity - 1,
                updated_at = ?
            WHERE
                user_id = ?
                AND item_key = ?
            """,
            (now, user_id, item_key),
        )
        if gacha_type == "trainee":
            acquire_trainee(
                connection,
                user_id=user_id,
                result=selected_card,
                now=now,
                spotlight_eligible=False,
                reference_type="trainee_selector",
                reference_id=f"{user_id}:{card_id}:{now}",
                star_piece_reward=60,
            )
        else:
            existing = connection.execute(
                """
                SELECT copies_owned
                FROM support_inventory
                WHERE
                    user_id = ?
                    AND support_id = ?
                """,
                (user_id, card_id),
            ).fetchone()
            if existing is not None:
                connection.execute(
                    """
                    UPDATE support_inventory
                    SET
                        copies_owned =
                            copies_owned + 1,
                        updated_at = ?
                    WHERE
                        user_id = ?
                        AND support_id = ?
                    """,
                    (now, user_id, card_id),
                )
            else:
                connection.execute(
                    """
                    INSERT INTO support_inventory (
                        user_id,
                        support_id,
                        copies_owned,
                        crystal_uncaps_used,
                        first_obtained_at,
                        updated_at
                    )
                    VALUES (?, ?, 1, 0, ?, ?)
                    """,
                    (user_id, card_id, now, now),
                )
    return selected_card


def get_owned_held_items(user_id):
    items = get_items(user_id)
    owned = []
    for item in items:
        item_key = item.get("item_key")
        quantity = int(item.get("quantity", 0))
        if item_key not in HELD_ITEM_DEFINITIONS:
            continue
        if quantity <= 0:
            continue
        owned.append(
            {
                "item_key": item_key,
                "quantity": quantity,
                "definition": HELD_ITEM_DEFINITIONS[item_key],
            }
        )
    return owned


def get_available_held_item_trainees(user_id):
    team = get_game_team(user_id)
    available = []
    for slot in team:
        card_id = slot.get("trainee_card_id")
        if card_id is None:
            continue
        card_id = int(card_id)
        if len(get_held_items(user_id, card_id)) >= 2:
            continue
        available.append(slot)
    return available


async def require_linked_game_player(ctx):
    viewer_id = await asyncio.to_thread(get_linked_viewer_id, ctx.author.id)
    if viewer_id is None:
        await ctx.send("❌ Your game account is not linked to a club identity.")
        return None
    try:
        context = getattr(ctx, "club_context", None)
        if context is None:
            guild_id = getattr(getattr(ctx, "guild", None), "id", None)
            if guild_id is None:
                raise ClubAccessError("unapproved")
            context = await asyncio.to_thread(require_active_club_context, guild_id)
            ctx.club_context = context
        await asyncio.to_thread(require_active_member, context, ctx.author.id)
    except ClubAccessError as error:
        await ctx.send(f"❌ {error.message}")
        return None
    player = await asyncio.to_thread(
        get_or_create_player,
        user_id=ctx.author.id, display_name=ctx.author.display_name,
    )
    return player


def find_game_player_by_club_name(player_name, club_id):
    members_db = load_club_members(club_id)
    viewer_id, club_player = find_player(player_name, members_db)
    if not club_player:
        return (None, None, None)
    with database_connection() as connection:
        game_player = connection.execute(
            """
            SELECT *
            FROM players
            WHERE club_viewer_id = ?
            """,
            (str(viewer_id),),
        ).fetchone()
    if game_player is None:
        return (viewer_id, club_player, None)
    return (viewer_id, club_player, dict(game_player))


def format_limit_break(limit_break):
    if limit_break is None:
        return "None"
    limit_break = int(limit_break)
    if limit_break == 4:
        return "MLB"
    return f"{limit_break}LB"


STAT_DISPLAY_ROWS = (
    ("speed", SPEED_EMOJI, "Speed"),
    ("stamina", STAMINA_EMOJI, "Stamina"),
    ("power", POWER_EMOJI, "Power"),
    ("guts", GUTS_EMOJI, "Guts"),
    ("wit", WIT_EMOJI, "Wit"),
)


def format_stat_block(stats, additions=None):
    lines = []

    for stat_name, emoji, display_name in STAT_DISPLAY_ROWS:
        value = int(round(float(stats.get(stat_name, 0))))

        if additions is None:
            displayed_value = f"{value:,}"
        else:
            added = int(round(float(additions.get(stat_name, 0))))
            displayed_value = f"{value:,} (+{added:,})"

        lines.append(
            f"{emoji} {display_name}: **{displayed_value}**"
        )

    return "\n".join(lines)


def format_copy_allocation(
    allocated_copies,
    effective_copies,
):
    remaining_copies = max(
        0,
        int(effective_copies) - int(allocated_copies),
    )

    return (
        f"Allocated: **{int(allocated_copies):,}**\n"
        f"Effective copies: **{int(effective_copies):,}**\n"
        f"Remaining: **{remaining_copies:,}**"
    )


def get_equipped_support_breakdown(
    calculated,
    deck_slot,
    support_id,
):
    return next(
        (
            support
            for support in calculated.get("supports", [])
            if int(support["deck_slot"]) == int(deck_slot)
            and int(support["support_id"]) == int(support_id)
        ),
        None,
    )


def calculate_stats_without_support(
    calculated,
    support_breakdown,
):
    support_effect = (
        support_breakdown.get("effect", {})
        if support_breakdown
        else {}
    )
    uncapped_stats = calculated.get(
        "uncapped_stats",
        calculated["exact_stats"],
    )

    previous_stats = {}

    for stat_name in STAT_NAMES:
        value_without_support = (
            float(uncapped_stats.get(stat_name, 0))
            - float(support_effect.get(stat_name, 0))
        )
        previous_stats[stat_name] = int(
            round(
                min(
                    float(MAX_STAT),
                    max(0.0, value_without_support),
                )
            )
        )

    return previous_stats


def format_pal_current_stats(calculated):
    lines = []
    growth_rates = calculated.get("stat_bonuses", {})

    for stat_name, emoji, display_name in STAT_DISPLAY_ROWS:
        displayed_stat = int(
            round(float(calculated["stats"].get(stat_name, 0)))
        )
        exact_stat = float(
            calculated["exact_stats"].get(stat_name, 0)
        )
        growth_rate = float(
            growth_rates.get(stat_name, 0)
        )
        growth_multiplier = max(
            0.01,
            1.0 + growth_rate / 100.0,
        )

        remaining_stat = max(
            0.0,
            float(MAX_STAT) - exact_stat,
        )
        raw_points_needed = (
            remaining_stat / growth_multiplier
        )

        if raw_points_needed <= 0:
            points_text = "Maxed"
        else:
            points_needed = int(
                math.ceil(raw_points_needed - 1e-9)
            )
            point_word = (
                "point"
                if points_needed == 1
                else "points"
            )
            points_text = (
                f"{points_needed:,} Pal "
                f"{point_word} to max"
            )

        lines.append(
            f"{emoji} {display_name}: "
            f"**{displayed_stat:,}** — "
            f"**{points_text}**"
        )

    return "\n".join(lines)


ITEM_DISPLAY_NAMES = {
    "trainee_single_tickets": "Trainee Scout Tickets",
    "support_single_tickets": "Support Card Scout Tickets",
    "enhanced_trainee_pulls": "Enhanced Trainee Scout Tickets",
    "enhanced_support_pulls": "Enhanced Support Card Scout Tickets",
    "ssr_uncap_crystals": "Rainbow Uncap Crystals",
    "sr_uncap_crystals": "Gold Uncap Crystals",
    "ssr_selector_tickets": "SSR Support Card Selector Tickets",
    "three_star_selector_tickets": "⭐⭐⭐ Trainee Selector Tickets",
    "fishing_coins": "Fishing Coins",
    "aptitude_enhancement_manual": "Aptitude Enhancement Manual",
    "bullet_shot": "Bullet Shot!",
    "little_miss_monster": "Little Miss ♪ Monster ☆",
    "all_in_on_japans_stage": "All In on Japan's Stage",
}


def format_item_name(item_key):
    return ITEM_DISPLAY_NAMES.get(item_key, item_key.replace("_", " ").title())


def format_permanent_featured_cards(session):
    choices = session.get_exchange_choices()
    if not choices:
        return f"No exchangeable featured {session.high_rarity_label}."
    return "\n".join(f"🌟 **{card['display_name']}**" for card in choices[:15]) + (
        f"\n*And {len(choices) - 15} more...*" if len(choices) > 15 else ""
    )


def build_permanent_gacha_embed(session):
    balance = get_balance(session.owner_id)
    tickets = get_ticket_count(session.owner_id, session.gacha_type)
    exchange_points = get_exchange_points(
        session.owner_id, session.gacha_type, session.banner_number
    )
    embed = discord.Embed(
        title=(
            f"{BANNER_EMOJI} "
            f"Permanent {session.type_label} Gacha "
            f"— Banner #{session.banner_number}"
        ),
        description=(
            f"### Featured {session.high_rarity_label}\n"
            f"{format_permanent_featured_cards(session)}\n\n"
            "Cards obtained here are permanently "
            "added to your inventory."
        ),
        color=discord.Color.gold(),
    )
    embed.add_field(
        name=(f"{CARAT_EMOJI}  Carats"), value=f"**{balance:,}**", inline=True
    )
    embed.add_field(
        name=(
            f"{TRAINEE_SCOUT_TICKET_EMOJI if session.gacha_type == 'trainee' else SUPPORT_CARD_SCOUT_TICKET_EMOJI} "
            "Tickets"
        ),
        value=f"**{tickets:,}**",
        inline=True,
    )
    embed.add_field(
        name="Exchange Points",
        value=(f"**{exchange_points:,}/200**\nBanner #{session.banner_number}"),
        inline=True,
    )
    embed.add_field(
        name="Pulls This Session", value=f"**{session.session_pulls:,}**", inline=True
    )
    embed.add_field(
        name=(f"{session.high_rarity_label} This Session"),
        value=(f"**{session.session_high_rarity_count:,}**"),
        inline=True,
    )
    embed.add_field(
        name=(
            f"{TRAINEES_EMOJI if session.gacha_type == 'trainee' else SUPPORT_CARDS_EMOJI} "
            "Latest Results"
        ),
        value=(session.format_latest_results())[:1024],
        inline=False,
    )
    embed.add_field(
        name=(
            f"{'⭐⭐⭐' if session.gacha_type == 'trainee' else SSR_EMOJI} Collection"
        ),
        value=(session.format_high_rarity_collection())[:1024],
        inline=False,
    )
    embed.set_footer(
        text=("Permanent pulls cannot be reset • Exchange Points are banner-specific")
    )
    expires_at = getattr(session, "expires_at", None)
    if expires_at is not None:
        embed.add_field(
            name="⏳ Session",
            value=(
                f"Controls expire "
                f"<t:{expires_at}:R>.\n\n"
                "Your Exchange Points are permanent. "
                "Use `!pull` again after this session "
                "expires to reopen the banner."
            ),
            inline=False,
        )
    return embed


def format_daily_reward_lines(result):
    rewards = result["rewards"]
    granted = result["granted"]
    lines = []
    if rewards.get("carats"):
        lines.append(f"{CARAT_EMOJI} **{rewards['carats']:,} Carats**")
    item_labels = {
        "trainee_single_tickets": (
            TRAINEE_SCOUT_TICKET_EMOJI,
            "Trainee single-pull ticket",
        ),
        "support_single_tickets": (
            SUPPORT_CARD_SCOUT_TICKET_EMOJI,
            "Support single-pull ticket",
        ),
        "ssr_uncap_crystals": (RAINBOW_UNCAP_CRYSTAL_EMOJI, "SSR uncap crystal"),
        "sr_uncap_crystals": (GOLD_UNCAP_CRYSTAL_EMOJI, "SR uncap crystal"),
        "ssr_selector_tickets": (
            SSR_SELECTOR_EMOJI,
            "Unrestricted SSR support card selector ticket",
        ),
        "three_star_selector_tickets": (
            THREE_STAR_SELECTOR_EMOJI,
            "Unrestricted ⭐⭐⭐ trainee selector ticket",
        ),
    }
    for item_key, item_data in item_labels.items():
        emoji, label = item_data
        quantity = int(rewards.get(item_key, 0))
        if not quantity:
            continue
        lines.append(
            f"{emoji} **{quantity:,}×** {label}" + ("" if quantity == 1 else "s")
        )
    epic_data = granted.get("enhanced_pulls")
    if epic_data:
        trainee_results = epic_data["trainee_results"]
        support_results = epic_data["support_results"]
        lines.append(
            f"{ENHANCED_TRAINEE_SCOUT_TICKET_EMOJI} **10 enhanced trainee pulls**"
        )
        lines.extend(f"• {pull['display_name']}" for pull in trainee_results)
        lines.append(
            f"{ENHANCED_SUPPORT_CARD_SCOUT_TICKET_EMOJI} "
            "**10 enhanced support card pulls**"
        )
        lines.extend(f"• {pull['display_name']}" for pull in support_results)
    return "\n".join(lines) or "No reward data."


PRACTICE_DISTANCE_RANGES = {
    "sprint": range(1000, 1401, 100),
    "mile": range(1500, 1801, 100),
    "medium": range(1900, 2401, 100),
    "long": range(2500, 3601, 100),
}


class SupportUncapView(discord.ui.View):
    def __init__(self, owner_id, support_id, rarity, amount, display_name):
        super().__init__(timeout=120)
        self.owner_id = int(owner_id)
        self.support_id = int(support_id)
        self.rarity = int(rarity)
        self.amount = int(amount)
        self.display_name = display_name
        if self.rarity == 3:
            self.crystal_emoji = RAINBOW_UNCAP_CRYSTAL_EMOJI
        elif self.rarity == 2:
            self.crystal_emoji = GOLD_UNCAP_CRYSTAL_EMOJI
        else:
            self.crystal_emoji = SUPPORT_CARDS_EMOJI
        self.confirm_button.emoji = self.crystal_emoji

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ Only the trainer who opened this confirmation can use it.",
            ephemeral=True,
        )
        return False

    @discord.ui.button(label="Use Crystals", style=discord.ButtonStyle.success)
    async def confirm_button(self, interaction, button):
        if self.rarity not in (2, 3):
            await interaction.response.send_message(
                "❌ R support cards cannot use uncap crystals.", ephemeral=True
            )
            return
        try:
            result = apply_support_uncap_crystals(
                self.owner_id, self.support_id, self.rarity, self.amount
            )
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        for item in self.children:
            item.disabled = True
        embed = discord.Embed(
            title=(f"{self.crystal_emoji} Support Card Uncapped"),
            description=(
                f"## {self.display_name}\n"
                f"Used {self.crystal_emoji} "
                f"**{self.amount:,}** "
                "uncap crystal" + ("" if self.amount == 1 else "s") + "."
            ),
            color=discord.Color.green(),
        )
        embed.add_field(
            name="Effective Copies",
            value=(f"**{result['effective_copies']:,}**"),
            inline=True,
        )
        embed.add_field(
            name="Maximum Single Instance",
            value=(
                "**MLB / 4LB**"
                if (result["maximum_single_instance_lb"] == 4)
                else (f"**{result['maximum_single_instance_lb']}LB**")
            ),
            inline=True,
        )
        embed.add_field(
            name=(f"{self.crystal_emoji} Crystals Remaining"),
            value=(f"**{result['crystals_available']:,}**"),
            inline=True,
        )
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger)
    async def cancel_button(self, interaction, button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            content="Uncap cancelled.", embed=None, view=self
        )


class PermanentExchangeSelect(discord.ui.Select):
    def __init__(self, exchange_view):
        self.exchange_view = exchange_view
        current_cards = exchange_view.get_current_cards()
        options = [
            discord.SelectOption(
                label=card["display_name"][:100],
                value=str(card["id"]),
                description=("Exchange 200 permanent Exchange Points"),
                emoji="🌟",
            )
            for card in current_cards
        ]
        super().__init__(
            placeholder=("Choose a permanent exchange reward"),
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction):
        parent_view = self.exchange_view.parent_view
        try:
            selected = exchange_permanent_card(parent_view.session, self.values[0])
            parent_view.refresh_resource_buttons()
            if parent_view.message:
                await parent_view.message.edit(
                    embed=build_permanent_gacha_embed(parent_view.session),
                    view=parent_view,
                )
            await interaction.response.edit_message(
                content=(
                    f"✅ Permanently exchanged for **{selected['display_name']}**."
                    + (
                        f" You received **{selected['star_pieces_awarded']:,} "
                        "Star Pieces**."
                        if int(selected.get("star_pieces_awarded", 0))
                        else ""
                    )
                ),
                view=None,
            )
        except Exception as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)


class PermanentExchangePageButton(discord.ui.Button):
    def __init__(self, exchange_view, direction):
        self.exchange_view = exchange_view
        self.direction = direction
        super().__init__(
            label=("Previous" if direction == -1 else "Next"),
            style=discord.ButtonStyle.secondary,
            row=1,
        )

    async def callback(self, interaction):
        new_page = self.exchange_view.page + self.direction
        if new_page < 0 or new_page >= self.exchange_view.total_pages():
            await interaction.response.defer()
            return
        self.exchange_view.page = new_page
        self.exchange_view.rebuild_items()
        await interaction.response.edit_message(
            content=(self.exchange_view.page_message()), view=self.exchange_view
        )


class PermanentExchangeView(discord.ui.View):
    def __init__(self, parent_view):
        super().__init__(timeout=120)
        self.parent_view = parent_view
        self.page = 0
        self.per_page = 25
        self.cards = parent_view.session.get_exchange_choices()
        self.rebuild_items()

    def total_pages(self):
        return max(1, (len(self.cards) + self.per_page - 1) // self.per_page)

    def get_current_cards(self):
        start = self.page * self.per_page
        return self.cards[start : start + self.per_page]

    def page_message(self):
        return (
            "Select a featured high-rarity card "
            "for 200 Exchange Points.\n"
            f"Page **{self.page + 1}/"
            f"{self.total_pages()}**"
        )

    def rebuild_items(self):
        self.clear_items()
        if self.get_current_cards():
            self.add_item(PermanentExchangeSelect(self))
        if self.total_pages() > 1:
            previous = PermanentExchangePageButton(self, -1)
            next_button = PermanentExchangePageButton(self, 1)
            previous.disabled = self.page == 0
            next_button.disabled = self.page >= self.total_pages() - 1
            self.add_item(previous)
            self.add_item(next_button)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.parent_view.session.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This exchange belongs to another trainer.", ephemeral=True
        )
        return False


class SelectorConfirmView(discord.ui.View):
    def __init__(self, owner_id, selector_type, selected_card):
        super().__init__(timeout=120)
        self.owner_id = int(owner_id)
        self.selector_type = selector_type
        self.selected_card = selected_card

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "❌ This selector belongs to another trainer.", ephemeral=True
            )
            return False
        if get_linked_viewer_id(interaction.user.id) is None:
            await interaction.response.send_message(
                "❌ Your game account is not linked to a club identity.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.success)
    async def confirm_button(self, interaction, button):
        try:
            selected = use_selector_ticket(
                self.owner_id, self.selector_type, self.selected_card
            )
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        for item in self.children:
            item.disabled = True
        config_data = get_selector_config(self.selector_type)
        await interaction.response.edit_message(
            content=(
                f"✅ {config_data['emoji']} Selected **{selected['display_name']}**."
                + (
                    f" You received **{selected['star_pieces_awarded']:,} "
                    "Star Pieces**."
                    if int(selected.get("star_pieces_awarded", 0))
                    else ""
                )
            ),
            embed=None,
            view=self,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger)
    async def cancel_button(self, interaction, button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            content="Selector cancelled.", embed=None, view=self
        )


class SelectorSelect(discord.ui.Select):
    def __init__(self, selector_view):
        self.selector_view = selector_view
        current_cards = selector_view.get_current_cards()
        config_data = get_selector_config(selector_view.selector_type)
        options = [
            discord.SelectOption(
                label=(card["display_name"][:100]), value=str(card["id"])
            )
            for card in current_cards
        ]
        super().__init__(
            placeholder=(f"Choose a {config_data['selection_name']}"),
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction):
        selected_id = int(self.values[0])
        selected = next(
            (
                card
                for card in self.selector_view.cards
                if int(card["id"]) == selected_id
            ),
            None,
        )
        if selected is None:
            await interaction.response.send_message(
                "❌ That card could not be found.", ephemeral=True
            )
            return
        config_data = get_selector_config(self.selector_view.selector_type)
        confirm_view = SelectorConfirmView(
            owner_id=(self.selector_view.owner_id),
            selector_type=(self.selector_view.selector_type),
            selected_card=selected,
        )
        embed = discord.Embed(
            title=(f"{config_data['emoji']} Confirm Selector"),
            description=(
                f"Use **1 "
                f"{config_data['ticket_name']}** "
                "to obtain:\n\n"
                f"## {selected['display_name']}"
            ),
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(
            embed=embed, view=confirm_view, ephemeral=True
        )


class SelectorPageButton(discord.ui.Button):
    def __init__(self, selector_view, direction):
        self.selector_view = selector_view
        self.direction = int(direction)
        super().__init__(
            label=("Previous" if direction == -1 else "Next"),
            style=discord.ButtonStyle.secondary,
            row=1,
        )

    async def callback(self, interaction):
        new_page = self.selector_view.page + self.direction
        if new_page < 0 or new_page >= self.selector_view.total_pages():
            await interaction.response.defer()
            return
        self.selector_view.page = new_page
        self.selector_view.rebuild_items()
        await interaction.response.edit_message(
            embed=(self.selector_view.build_embed()), view=self.selector_view
        )


class SelectorView(discord.ui.View):
    def __init__(self, owner_id, selector_type):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.selector_type = selector_type
        self.page = 0
        self.per_page = 25
        self.cards = get_selector_choices(selector_type)
        self.rebuild_items()

    def total_pages(self):
        return max(1, (len(self.cards) + self.per_page - 1) // self.per_page)

    def get_current_cards(self):
        start = self.page * self.per_page
        return self.cards[start : start + self.per_page]

    def build_embed(self):
        config_data = get_selector_config(self.selector_type)
        tickets = get_game_item_quantity(self.owner_id, config_data["item_key"])
        return discord.Embed(
            title=(f"{config_data['emoji']} {config_data['ticket_name']}"),
            description=(
                f"Choose any available "
                f"{config_data['reward_name']}.\n\n"
                f"**Tickets owned:** {tickets:,}\n"
                f"**Page:** "
                f"{self.page + 1}/"
                f"{self.total_pages()}"
            ),
            color=discord.Color.gold(),
        )

    def rebuild_items(self):
        self.clear_items()
        if self.get_current_cards():
            self.add_item(SelectorSelect(self))
        if self.total_pages() > 1:
            previous = SelectorPageButton(self, -1)
            next_button = SelectorPageButton(self, 1)
            previous.disabled = self.page == 0
            next_button.disabled = self.page >= self.total_pages() - 1
            self.add_item(previous)
            self.add_item(next_button)

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "❌ This selector belongs to another trainer.", ephemeral=True
            )
            return False
        if get_linked_viewer_id(interaction.user.id) is None:
            await interaction.response.send_message(
                "❌ Your game account is not linked to a club identity.",
                ephemeral=True,
            )
            return False
        return True


def get_game_item_quantity(user_id, item_key):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT quantity
            FROM items
            WHERE
                user_id = ?
                AND item_key = ?
            """,
            (int(user_id), str(item_key)),
        ).fetchone()
    if row is None:
        return 0
    return int(row["quantity"])


class PermanentGachaView(discord.ui.View):
    def __init__(self, session):
        super().__init__(timeout=600)
        self.session = session
        self.message = None
        self.draw_lock = asyncio.Lock()
        self.expires_at = int(time.time() + 600)
        self.session.expires_at = self.expires_at
        if self.session.gacha_type == "trainee":
            self.normal_ticket_key = "trainee_single_tickets"
            self.enhanced_ticket_key = "enhanced_trainee_pulls"
            self.normal_ticket_emoji = TRAINEE_SCOUT_TICKET_EMOJI
            self.enhanced_ticket_emoji = ENHANCED_TRAINEE_SCOUT_TICKET_EMOJI
        else:
            self.normal_ticket_key = "support_single_tickets"
            self.enhanced_ticket_key = "enhanced_support_pulls"
            self.normal_ticket_emoji = SUPPORT_CARD_SCOUT_TICKET_EMOJI
            self.enhanced_ticket_emoji = ENHANCED_SUPPORT_CARD_SCOUT_TICKET_EMOJI
        self.draw_one_ticket_button = discord.ui.Button(
            label="Use 1 Ticket",
            style=discord.ButtonStyle.secondary,
            emoji=self.normal_ticket_emoji,
            row=1,
        )
        self.draw_one_ticket_button.callback = self.draw_one_ticket_callback
        self.draw_ten_tickets_button = discord.ui.Button(
            label="Use 10 Tickets",
            style=discord.ButtonStyle.secondary,
            emoji=self.normal_ticket_emoji,
            row=1,
        )
        self.draw_ten_tickets_button.callback = self.draw_ten_tickets_callback
        self.enhanced_ticket_button = discord.ui.Button(
            label="Use 1 Ticket",
            style=discord.ButtonStyle.secondary,
            emoji=self.enhanced_ticket_emoji,
            row=1,
        )
        self.enhanced_ticket_button.callback = self.draw_enhanced_ticket_callback
        self.enhanced_ten_tickets_button = discord.ui.Button(
            label="Use 10 Tickets",
            style=discord.ButtonStyle.secondary,
            emoji=self.enhanced_ticket_emoji,
            row=1,
        )
        self.enhanced_ten_tickets_button.callback = (
            self.draw_ten_enhanced_tickets_callback
        )
        self.exchange_button = discord.ui.Button(
            label="Exchange (200)",
            style=(discord.ButtonStyle.secondary),
            emoji="⭐",
            row=0,
        )
        self.exchange_button.callback = self.exchange_callback
        self.refresh_resource_buttons()

    async def interaction_check(self, interaction):
        if interaction.user.id == self.session.owner_id:
            return True
        await interaction.response.send_message(
            "❌ Only the trainer who opened this permanent gacha can use it.",
            ephemeral=True,
        )
        return False

    def refresh_resource_buttons(self):
        normal_tickets = get_game_item_quantity(
            self.session.owner_id, self.normal_ticket_key
        )
        enhanced_tickets = get_game_item_quantity(
            self.session.owner_id, self.enhanced_ticket_key
        )
        points = get_exchange_points(
            self.session.owner_id, self.session.gacha_type, self.session.banner_number
        )
        #
        # Normal single ticket.
        #
        if normal_tickets >= 1 and self.draw_one_ticket_button not in self.children:
            self.add_item(self.draw_one_ticket_button)
        elif normal_tickets < 1 and self.draw_one_ticket_button in self.children:
            self.remove_item(self.draw_one_ticket_button)
        #
        # Normal ten tickets.
        #
        if normal_tickets >= 10 and self.draw_ten_tickets_button not in self.children:
            self.add_item(self.draw_ten_tickets_button)
        elif normal_tickets < 10 and self.draw_ten_tickets_button in self.children:
            self.remove_item(self.draw_ten_tickets_button)
        #
        # Enhanced ticket.
        #
        if enhanced_tickets >= 1 and self.enhanced_ticket_button not in self.children:
            self.add_item(self.enhanced_ticket_button)
        elif enhanced_tickets < 1 and self.enhanced_ticket_button in self.children:
            self.remove_item(self.enhanced_ticket_button)
        #
        # Enhanced ten tickets.
        #
        if (
            enhanced_tickets >= 10
            and self.enhanced_ten_tickets_button not in self.children
        ):
            self.add_item(self.enhanced_ten_tickets_button)
        elif (
            enhanced_tickets < 10 and self.enhanced_ten_tickets_button in self.children
        ):
            self.remove_item(self.enhanced_ten_tickets_button)
        #
        # Exchange.
        #
        should_show_exchange = points >= 200 and bool(
            self.session.get_exchange_choices()
        )
        if should_show_exchange and self.exchange_button not in self.children:
            self.add_item(self.exchange_button)
        elif not should_show_exchange and self.exchange_button in self.children:
            self.remove_item(self.exchange_button)

    async def run_draw(self, interaction, amount, payment_method):
        try:
            await interaction.response.defer()
        except discord.NotFound:
            return
        try:
            async with self.draw_lock:
                perform_permanent_draw(
                    session=self.session, amount=amount, payment_method=payment_method
                )
                self.refresh_resource_buttons()
                await interaction.edit_original_response(
                    embed=build_permanent_gacha_embed(self.session), view=self
                )
        except Exception as error:
            try:
                await interaction.followup.send(f"❌ {error}", ephemeral=True)
            except discord.NotFound:
                pass

    async def exchange_callback(self, interaction):
        points = get_exchange_points(
            self.session.owner_id, self.session.gacha_type, self.session.banner_number
        )
        if points < 200:
            await interaction.response.send_message(
                "❌ You need 200 Exchange Points.", ephemeral=True
            )
            return
        exchange_view = PermanentExchangeView(self)
        await interaction.response.send_message(
            exchange_view.page_message(), view=exchange_view, ephemeral=True
        )

    @discord.ui.button(
        label="Draw 1 — 150",
        style=discord.ButtonStyle.primary,
        emoji=CARAT_EMOJI,
        row=0,
    )
    async def draw_one_carats(self, interaction, button):
        await self.run_draw(interaction, 1, "carats")

    @discord.ui.button(
        label="Draw 10 — 1,500",
        style=discord.ButtonStyle.success,
        emoji=CARAT_EMOJI,
        row=0,
    )
    async def draw_ten_carats(self, interaction, button):
        await self.run_draw(interaction, 10, "carats")

    async def draw_one_ticket_callback(self, interaction):
        await self.run_draw(interaction, 1, "tickets")

    async def draw_ten_tickets_callback(self, interaction):
        await self.run_draw(interaction, 10, "tickets")

    async def draw_enhanced_ticket_callback(self, interaction):
        await self.run_draw(interaction, 1, "enhanced_ticket")

    async def draw_ten_enhanced_tickets_callback(self, interaction):
        await self.run_draw(interaction, 10, "enhanced_ticket")

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class EquipItemSelect(discord.ui.Select):
    def __init__(self, parent_view):
        self.parent_view = parent_view
        items = get_owned_held_items(parent_view.owner_id)
        options = []
        for item in items:
            definition = item["definition"]
            options.append(
                discord.SelectOption(
                    label=(definition["name"][:100]),
                    value=(item["item_key"]),
                    description=(
                        f"Owned: {item['quantity']} • {definition['description']}"
                    )[:100],
                )
            )
        super().__init__(
            placeholder=("Choose a held item"),
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        item_key = self.values[0]
        available_trainees = get_available_held_item_trainees(self.parent_view.owner_id)
        if not available_trainees:
            await interaction.response.edit_message(
                content=(
                    "❌ You do not have any available "
                    "team Umamusume who can hold this item.\n\n"
                    "Your team is either empty or every "
                    "equipped Umamusume already has "
                    "two held items."
                ),
                embed=None,
                view=None,
            )
            return
        view = EquipItemTraineeView(
            owner_id=(self.parent_view.owner_id), item_key=item_key
        )
        definition = HELD_ITEM_DEFINITIONS[item_key]
        embed = discord.Embed(
            title="🎒 Equip Held Item",
            description=(
                f"Selected:\n\n"
                f"## {definition['name']}\n"
                f"{definition['description']}\n\n"
                "Now choose the Umamusume "
                "you want to equip it to."
            ),
            color=discord.Color.gold(),
        )
        await interaction.response.edit_message(embed=embed, view=view)


class EquipItemView(discord.ui.View):
    def __init__(self, owner_id):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.add_item(EquipItemSelect(self))

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This item menu belongs to another trainer.", ephemeral=True
        )
        return False


class EquipItemTraineeSelect(discord.ui.Select):
    def __init__(self, parent_view):
        self.parent_view = parent_view
        team = get_game_team(parent_view.owner_id)
        name_lookup = build_trainee_name_lookup()
        options = []
        for team_slot in team:
            card_id = team_slot.get("trainee_card_id")
            if card_id is None:
                continue
            card_id = int(card_id)
            #
            equipped_items = get_held_items(parent_view.owner_id, card_id)
            if len(equipped_items) >= 2:
                continue
            card_data = name_lookup.get(card_id, {})
            display_name = card_data.get("display_name", f"Unknown Trainee ({card_id})")
            slot_number = int(team_slot["slot_number"])
            options.append(
                discord.SelectOption(
                    label=display_name[:100],
                    value=str(card_id),
                    description=(f"Team Slot {slot_number} • {len(equipped_items)}/2 items"),
                )
            )
        super().__init__(
            placeholder=("Choose a team Umamusume"),
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        card_id = int(self.values[0])
        item_key = self.parent_view.item_key
        definition = HELD_ITEM_DEFINITIONS[item_key]
        if definition["type"] == "aptitude_boost":
            available_aptitudes = selectable_aptitude_manual_targets(
                self.parent_view.owner_id,
                card_id,
            )
            if not available_aptitudes:
                await interaction.response.send_message(
                    "❌ Every aptitude for this Umamusume is already **S**.",
                    ephemeral=True,
                )
                return
            view = AptitudeItemSelectView(
                owner_id=(self.parent_view.owner_id),
                card_id=card_id,
                item_key=item_key,
                available_aptitudes=available_aptitudes,
            )
            embed = discord.Embed(
                title=("📈 Choose Aptitude"),
                description=(
                    "Choose which aptitude this item should increase by one tier."
                ),
                color=(discord.Color.gold()),
            )
            await interaction.response.edit_message(embed=embed, view=view)
            return
        #
        # Future held items that do not require
        # extra configuration can equip directly.
        #
        try:
            equip_held_item(
                user_id=(self.parent_view.owner_id), card_id=card_id, item_key=item_key
            )
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        await interaction.response.edit_message(
            content=("✅ Held item equipped."), embed=None, view=None
        )


class EquipItemTraineeView(discord.ui.View):
    def __init__(self, owner_id, item_key):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.item_key = item_key
        self.add_item(EquipItemTraineeSelect(self))

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This item menu belongs to another trainer.", ephemeral=True
        )
        return False


APTITUDE_DISPLAY_NAMES = {
    "turf": "Turf",
    "dirt": "Dirt",
    "sprint": "Sprint",
    "mile": "Mile",
    "medium": "Medium",
    "long": "Long",
}


def selectable_aptitude_manual_targets(user_id, card_id):
    """Return the equipped trainee's effective grades below the S cap."""
    for team_slot in get_game_team(user_id):
        if int(team_slot.get("trainee_card_id") or 0) != int(card_id):
            continue
        calculated = calculate_uma_stats(user_id, int(team_slot["slot_number"]))
        if calculated is None:
            return []
        return selectable_aptitude_boosts(calculated.get("aptitudes"))
    return []


class AptitudeItemSelect(discord.ui.Select):
    def __init__(self, parent_view):
        self.parent_view = parent_view
        options = [
            discord.SelectOption(label=display_name, value=aptitude_key)
            for (aptitude_key, display_name) in APTITUDE_DISPLAY_NAMES.items()
            if aptitude_key in parent_view.available_aptitudes
        ]
        super().__init__(
            placeholder=("Choose an aptitude"),
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        aptitude = self.values[0]
        available_aptitudes = selectable_aptitude_manual_targets(
            self.parent_view.owner_id,
            self.parent_view.card_id,
        )
        if aptitude not in available_aptitudes:
            await interaction.response.send_message(
                "❌ That aptitude is already **S** and cannot be increased further.",
                ephemeral=True,
            )
            return
        try:
            equip_held_item(
                user_id=(self.parent_view.owner_id),
                card_id=(self.parent_view.card_id),
                item_key=(self.parent_view.item_key),
                item_data=aptitude,
            )
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        name_lookup = build_trainee_name_lookup()
        trainee_name = name_lookup.get(self.parent_view.card_id, {}).get(
            "display_name", "Unknown Umamusume"
        )
        await interaction.response.edit_message(
            content=(
                f"✅ **{trainee_name}** equipped "
                f"**Aptitude Enhancement Manual**.\n"
                f"📈 **{APTITUDE_DISPLAY_NAMES[aptitude]}** "
                "will be increased by one tier."
            ),
            embed=None,
            view=None,
        )


class AptitudeItemSelectView(discord.ui.View):
    def __init__(self, owner_id, card_id, item_key, available_aptitudes):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.card_id = int(card_id)
        self.item_key = item_key
        self.available_aptitudes = frozenset(available_aptitudes)
        self.add_item(AptitudeItemSelect(self))

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This aptitude menu belongs to another trainer.", ephemeral=True
        )
        return False


class UnequipItemSelect(discord.ui.Select):
    def __init__(self, parent_view):
        self.parent_view = parent_view
        team = get_game_team(parent_view.owner_id)
        name_lookup = build_trainee_name_lookup()
        options = []
        for slot in team:
            card_id = slot.get("trainee_card_id")
            if card_id is None:
                continue
            card_id = int(card_id)
            trainee_name = name_lookup.get(card_id, {}).get(
                "display_name", f"Unknown Trainee ({card_id})"
            )
            slot_number = int(slot["slot_number"])
            for equipped in get_held_items(parent_view.owner_id, card_id):
                item_key = equipped["item_key"]
                item_name = HELD_ITEM_DEFINITIONS.get(item_key, {}).get("name", item_key)
                held_slot = int(equipped["slot_number"])
                options.append(
                    discord.SelectOption(
                        label=(f"{trainee_name} — {item_name}")[:100],
                        value=f"{card_id}:{held_slot}",
                        description=(f"Team Slot {slot_number} • Held Item Slot {held_slot}")[:100],
                    )
                )
        super().__init__(
            placeholder=("Choose an Umamusume"),
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        card_id_text, held_slot_text = self.values[0].split(":", 1)
        card_id = int(card_id_text)
        held_slot = int(held_slot_text)
        held_item = next(
            (item for item in get_held_items(self.parent_view.owner_id, card_id)
             if int(item["slot_number"]) == held_slot),
            None,
        )
        if held_item is None:
            await interaction.response.send_message(
                "❌ That Umamusume no longer has a held item.", ephemeral=True
            )
            return
        item_key = held_item["item_key"]
        try:
            unequip_held_item(self.parent_view.owner_id, card_id, held_slot)
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        item_name = HELD_ITEM_DEFINITIONS.get(item_key, {}).get("name", item_key)
        await interaction.response.edit_message(
            content=(
                f"✅ Unequipped "
                f"**{item_name}**.\n"
                "The item was returned "
                "to your inventory."
            ),
            embed=None,
            view=None,
        )


class UnequipItemView(discord.ui.View):
    def __init__(self, owner_id):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.add_item(UnequipItemSelect(self))

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This item menu belongs to another trainer.", ephemeral=True
        )
        return False


def find_owned_trainee_by_name(user_id, requested_name):
    requested_name = requested_name.strip().lower()
    trainee_lookup = build_trainee_name_lookup()
    owned_trainees = get_trainee_inventory(user_id)
    matches = []
    for row in owned_trainees:
        card_id = int(row["card_id"])
        card_data = trainee_lookup.get(card_id, {})
        display_name = card_data.get("display_name", "")
        if display_name.lower() == requested_name:
            return (card_id, display_name)
        if requested_name in display_name.lower():
            matches.append((card_id, display_name))
    if len(matches) == 1:
        return matches[0]
    return (None, None)


def find_trainee_by_name(requested_name):
    requested_name = requested_name.strip().lower()
    trainee_lookup = build_trainee_name_lookup()
    matches = []
    for card_id, card_data in trainee_lookup.items():
        display_name = str(card_data.get("display_name", ""))
        if display_name.lower() == requested_name:
            return (int(card_id), display_name, card_data)
        if requested_name in display_name.lower():
            matches.append((int(card_id), display_name, card_data))
    if len(matches) == 1:
        return matches[0]
    return (None, None, None)


def find_owned_support_by_name(user_id, requested_name):
    requested_name = requested_name.strip().lower()
    support_lookup = build_support_name_lookup()
    owned_supports = get_support_inventory(user_id)
    matches = []
    for row in owned_supports:
        support_id = int(row["support_id"])
        card_data = support_lookup.get(support_id, {})
        display_name = card_data.get("display_name", "")
        if display_name.lower() == requested_name:
            return (support_id, display_name, card_data)
        if requested_name in display_name.lower():
            matches.append((support_id, display_name, card_data))
    if len(matches) == 1:
        return matches[0]
    return (None, None, None)


class TraineeStarUnlockView(discord.ui.View):
    def __init__(
        self,
        owner_id,
        card_id,
        display_name,
        base_stars,
        target_stars,
    ):
        super().__init__(timeout=120)
        self.owner_id = int(owner_id)
        self.card_id = int(card_id)
        self.display_name = display_name
        self.base_stars = int(base_stars)
        self.target_stars = int(target_stars)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ Only the trainer who opened this Star menu can use it.",
            ephemeral=True,
        )
        return False

    @discord.ui.button(
        label="Confirm", style=discord.ButtonStyle.success, emoji="⭐"
    )
    async def confirm_button(self, interaction, button):
        try:
            result = star_unlock_trainee(
                self.owner_id,
                self.card_id,
                self.base_stars,
                expected_target_stars=self.target_stars,
            )
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        for item in self.children:
            item.disabled = True
        embed = discord.Embed(
            title="⭐ Trainee Star Unlock",
            description=(
                f"## {self.display_name}\n"
                + (
                    "Trainee successfully unlocked at "
                    if result["completed_action"] == "unlock"
                    else "Successfully upgraded to "
                )
                + f"{'⭐' * result['current_stars']}"
            ),
            color=discord.Color.gold(),
        )
        embed.add_field(
            name="Star Pieces Remaining",
            value=(f"**{result['star_pieces']:,}**"),
            inline=True,
        )
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger)
    async def cancel_button(self, interaction, button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            content="Star unlock cancelled.", embed=None, view=self
        )


class GachaExchangeSelect(discord.ui.Select):
    def __init__(self, exchange_view):
        self.exchange_view = exchange_view
        session = exchange_view.parent_view.session
        current_cards = exchange_view.get_current_cards()
        options = []
        for card in current_cards:
            display_name = card["display_name"]
            options.append(
                discord.SelectOption(
                    label=display_name[:100],
                    value=str(card["id"]),
                    description=(
                        f"Exchange 200 points for this {session.high_rarity_label}"
                    )[:100],
                    emoji="🌟",
                )
            )
        super().__init__(
            placeholder=(f"Choose a featured {session.high_rarity_label}"),
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction):
        parent_view = self.exchange_view.parent_view
        session = parent_view.session
        try:
            selected_card = session.exchange_card(self.values[0])
            parent_view.refresh_resource_buttons()
            if parent_view.message:
                await parent_view.message.edit(
                    embed=build_gacha_embed(session), view=parent_view
                )
            await interaction.response.edit_message(
                content=(
                    f"✅ Exchanged 200 points for **{selected_card['display_name']}**."
                ),
                view=None,
            )
        except Exception as error:
            print(f"[GACHA EXCHANGE ERROR] {type(error).__name__}: {error}")
            if interaction.response.is_done():
                await interaction.followup.send(
                    "❌ The exchange could not be completed.", ephemeral=True
                )
            else:
                await interaction.response.send_message(
                    "❌ The exchange could not be completed.", ephemeral=True
                )


class GachaExchangePageButton(discord.ui.Button):
    def __init__(self, exchange_view, direction):
        self.exchange_view = exchange_view
        self.direction = direction
        if direction == -1:
            label = "Previous"
            emoji = "◀️"
        else:
            label = "Next"
            emoji = "▶️"
        super().__init__(
            label=label, emoji=emoji, style=discord.ButtonStyle.secondary, row=1
        )

    async def callback(self, interaction):
        new_page = self.exchange_view.page + self.direction
        if new_page < 0 or new_page >= self.exchange_view.total_pages():
            await interaction.response.defer()
            return
        self.exchange_view.page = new_page
        self.exchange_view.rebuild_items()
        await interaction.response.edit_message(
            content=(self.exchange_view.get_page_message()), view=self.exchange_view
        )


class GachaExchangeSelectView(discord.ui.View):
    def __init__(self, parent_view):
        super().__init__(timeout=120)
        self.parent_view = parent_view
        self.page = 0
        self.per_page = 25
        self.featured_cards = parent_view.session.get_featured_high_rarity_cards()
        self.rebuild_items()

    def total_pages(self):
        return max(1, (len(self.featured_cards) + self.per_page - 1) // self.per_page)

    def get_current_cards(self):
        start = self.page * self.per_page
        end = start + self.per_page
        return self.featured_cards[start:end]

    def get_page_message(self):
        session = self.parent_view.session
        return (
            f"Select a featured "
            f"{session.high_rarity_label} "
            "to exchange for 200 points.\n"
            f"Page **{self.page + 1}"
            f"/{self.total_pages()}**"
        )

    def rebuild_items(self):
        self.clear_items()
        current_cards = self.get_current_cards()
        if current_cards:
            self.add_item(GachaExchangeSelect(self))
        if self.total_pages() > 1:
            previous_button = GachaExchangePageButton(self, -1)
            next_button = GachaExchangePageButton(self, 1)
            previous_button.disabled = self.page == 0
            next_button.disabled = self.page >= self.total_pages() - 1
            self.add_item(previous_button)
            self.add_item(next_button)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.parent_view.session.owner_id:
            return True
        await interaction.response.send_message(
            ("❌ Only the trainer who started this gacha can use this exchange."),
            ephemeral=True,
        )
        return False


class GachaExchangeButton(discord.ui.Button):
    def __init__(self, parent_view):
        super().__init__(
            label="Exchange (200)", style=discord.ButtonStyle.secondary, emoji="⭐"
        )
        self.parent_view = parent_view

    async def callback(self, interaction):
        session = self.parent_view.session
        if session.exchange_points < 200:
            await interaction.response.send_message(
                "❌ You need 200 Exchange Points.", ephemeral=True
            )
            return
        featured_cards = session.get_featured_high_rarity_cards()
        if not featured_cards:
            await interaction.response.send_message(
                (
                    "❌ This banner has no featured "
                    f"{session.high_rarity_label} "
                    "available for exchange."
                ),
                ephemeral=True,
            )
            return
        exchange_view = GachaExchangeSelectView(self.parent_view)
        await interaction.response.send_message(
            exchange_view.get_page_message(), view=exchange_view, ephemeral=True
        )


class GachaView(discord.ui.View):
    club_access_level = "installation"

    def __init__(self, session):
        self.draw_lock = asyncio.Lock()
        super().__init__(timeout=600)
        self.session = session
        self.message = None
        self.exchange_button = GachaExchangeButton(self)
        self.refresh_exchange_button()

    def refresh_exchange_button(self):
        has_button = self.exchange_button in self.children
        should_have_button = self.session.exchange_points >= 200 and bool(
            self.session.get_featured_high_rarity_cards()
        )
        if should_have_button and not has_button:
            self.add_item(self.exchange_button)
        elif not should_have_button and has_button:
            self.remove_item(self.exchange_button)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.session.owner_id:
            return True
        await interaction.response.send_message(
            ("❌ Only the trainer who started this gacha can use these buttons."),
            ephemeral=True,
        )
        return False

    async def handle_draw(self, interaction, amount):
        # Acknowledge the button immediately so Discord
        # does not expire the interaction.
        try:
            await interaction.response.defer()
        except discord.NotFound:
            # The interaction was already expired before
            # the bot could acknowledge it.
            return
        try:
            async with self.draw_lock:
                if amount == 1:
                    self.session.draw_one()
                elif amount == 10:
                    self.session.draw_ten()
                else:
                    raise ValueError("Invalid draw amount.")
                self.refresh_exchange_button()
                # Because the interaction was deferred,
                # use edit_original_response instead of
                # interaction.response.edit_message.
                await interaction.edit_original_response(
                    embed=build_gacha_embed(self.session), view=self
                )
        except Exception as error:
            print(f"[GACHA ERROR] {type(error).__name__}: {error}")
            try:
                await interaction.followup.send(
                    "❌ Something went wrong while performing the draw.",
                    ephemeral=True,
                )
            except discord.NotFound:
                pass

    @discord.ui.button(
        label="Draw 1 — 150",
        style=discord.ButtonStyle.primary,
        emoji=CARAT_EMOJI,
        row=0,
    )
    async def draw_one_button(self, interaction, button):
        await self.handle_draw(interaction, 1)

    @discord.ui.button(
        label="Draw 10 — 1,500",
        style=discord.ButtonStyle.success,
        emoji=CARAT_EMOJI,
        row=0,
    )
    async def draw_ten_button(self, interaction, button):
        await self.handle_draw(interaction, 10)

    @discord.ui.button(label="Reset", style=discord.ButtonStyle.danger, emoji="🔄")
    async def reset_button(self, interaction, button):
        try:
            await interaction.response.defer()
        except discord.NotFound:
            return
        self.session.reset()
        self.refresh_exchange_button()
        await interaction.edit_original_response(
            embed=build_gacha_embed(self.session), view=self
        )

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if not self.message:
            return
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass


class BannerListView(discord.ui.View):
    club_access_level = "installation"

    def __init__(
        self,
        owner_id,
        gacha_type,
        banner_entries,
        category_filter=None,
    ):
        super().__init__(timeout=300)
        self.owner_id = owner_id
        self.gacha_type = gacha_type
        self.banner_entries = banner_entries
        self.category_filter = category_filter
        self.page = 0
        self.per_page = 10
        self.message = None
        self.update_buttons()

    @property
    def type_label(self):
        if self.gacha_type == "trainee":
            return "Trainee"
        return "Support"

    def total_pages(self):
        return max(1, (len(self.banner_entries) + self.per_page - 1) // self.per_page)

    def update_buttons(self):
        self.previous_button.disabled = self.page == 0
        self.next_button.disabled = self.page >= self.total_pages() - 1

    def build_embed(self):
        start = self.page * self.per_page
        end = start + self.per_page
        current_entries = self.banner_entries[start:end]
        lines = []
        for entry in current_entries:
            banner_number = entry["banner_number"]
            pickup_names = entry["pickup_names"]
            start_date = entry.get("start_date") or "Unknown"
            end_date = entry.get("end_date") or "Unknown"
            pickup_text = "\n".join(f"　• {name}" for name in pickup_names)
            lines.append(
                f"### Banner #{banner_number}\n"
                f"📅 **{start_date} → {end_date}**\n"
                f"**Rate-up:**\n"
                f"{pickup_text}"
            )
        if lines:
            description = "\n\n".join(lines)
        else:
            description = "No banners were found."
        embed = discord.Embed(
            title=(
                f"{BANNER_EMOJI} {self.type_label} Banners"
                + (f" — {self.category_filter.title()}" if self.category_filter else "")
            ),
            description=description[:4096],
            color=discord.Color.gold(),
        )
        embed.set_footer(
            text=(
                f"Page {self.page + 1}"
                f"/{self.total_pages()} • "
                f"Use !gacha "
                f"{self.gacha_type} "
                f"<banner number>"
            )
        )
        return embed

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            ("❌ Only the trainer who opened this banner list can use its buttons."),
            ephemeral=True,
        )
        return False

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.primary)
    async def previous_button(self, interaction, button):
        if self.page > 0:
            self.page -= 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.primary)
    async def next_button(self, interaction, button):
        if self.page < self.total_pages() - 1:
            self.page += 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if not self.message:
            return
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass


class ProfileView(discord.ui.View):
    club_access_level = "installation"

    def __init__(self, player_name, gains):
        super().__init__(timeout=300)
        self.player_name = player_name
        self.gains = gains

    @discord.ui.button(label="Today", style=discord.ButtonStyle.primary)
    async def today_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        embed = discord.Embed(
            title=f"📅 {self.player_name}",
            description="Today's Fan Gain",
            color=discord.Color.blue(),
        )
        embed.add_field(name="Fan Gain", value=f"{self.gains['today']:,}", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="This Week", style=discord.ButtonStyle.primary)
    async def week_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        embed = discord.Embed(
            title=f"📈 {self.player_name}",
            description="This Week's Fan Gain",
            color=discord.Color.blue(),
        )
        embed.add_field(name="Fan Gain", value=f"{self.gains['week']:,}", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="This Month", style=discord.ButtonStyle.primary)
    async def month_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        embed = discord.Embed(
            title=f"🗓️ {self.player_name}",
            description="This Month's Fan Gain",
            color=discord.Color.blue(),
        )
        embed.add_field(name="Fan Gain", value=f"{self.gains['month']:,}", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)


class EconomyLogView(discord.ui.View):
    def __init__(self, owner_id, pages):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.pages = pages
        self.page = 0
        self.update_buttons()

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ Only the trainer who opened this economy log can use it.",
            ephemeral=True,
        )
        return False

    def update_buttons(self):
        self.previous_button.disabled = self.page == 0
        self.next_button.disabled = self.page >= len(self.pages) - 1

    @discord.ui.button(label="Previous", emoji="◀️", style=discord.ButtonStyle.secondary)
    async def previous_button(self, interaction, button):
        if self.page > 0:
            self.page -= 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction, button):
        if self.page < len(self.pages) - 1:
            self.page += 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)


class PracticeRacetrackSelect(discord.ui.Select):
    def __init__(self, view):
        self.practice_view = view
        options = [
            discord.SelectOption(
                label=racetrack,
                value=racetrack,
                default=(view.venue == racetrack),
            )
            for racetrack in racetracks_for_surface(view.surface)
        ]
        super().__init__(
            placeholder="Select racetrack",
            options=options,
            row=0,
        )

    async def callback(self, interaction):
        self.practice_view.venue = self.values[0]
        self.practice_view.rebuild_items()
        await interaction.response.edit_message(
            embed=self.practice_view.build_embed(),
            view=self.practice_view,
        )


class PracticeSurfaceSelect(discord.ui.Select):
    def __init__(self, view):
        self.practice_view = view
        options = [
            discord.SelectOption(
                label="Turf",
                value="turf",
                emoji=TURF_EMOJI,
                default=(view.surface == "turf"),
            ),
            discord.SelectOption(
                label="Dirt",
                value="dirt",
                emoji=DIRT_EMOJI,
                default=(view.surface == "dirt"),
            ),
        ]
        super().__init__(placeholder="Select surface", options=options, row=1)

    async def callback(self, interaction):
        self.practice_view.surface = self.values[0]
        valid_racetracks = racetracks_for_surface(self.practice_view.surface)
        if self.practice_view.venue not in valid_racetracks:
            self.practice_view.venue = valid_racetracks[0]
        self.practice_view.rebuild_items()
        await interaction.response.edit_message(
            embed=(self.practice_view.build_embed()), view=self.practice_view
        )


class PracticeCategorySelect(discord.ui.Select):
    def __init__(self, view):
        self.practice_view = view
        emoji_map = {
            "sprint": SPRINT_EMOJI,
            "mile": MILE_EMOJI,
            "medium": MEDIUM_EMOJI,
            "long": LONG_EMOJI,
        }
        options = [
            discord.SelectOption(
                label=name.title(),
                value=name,
                emoji=emoji_map[name],
                default=(view.distance_category == name),
            )
            for name in ("sprint", "mile", "medium", "long")
        ]
        super().__init__(
            placeholder=("Select distance category"), options=options, row=2
        )

    async def callback(self, interaction):
        self.practice_view.distance_category = self.values[0]
        self.practice_view.distance_meters = next(
            iter(PRACTICE_DISTANCE_RANGES[self.values[0]])
        )
        self.practice_view.rebuild_items()
        await interaction.response.edit_message(
            embed=(self.practice_view.build_embed()), view=self.practice_view
        )


class PracticeDistanceSelect(discord.ui.Select):
    def __init__(self, view):
        self.practice_view = view
        options = [
            discord.SelectOption(
                label=f"{distance:,}m",
                value=str(distance),
                default=(distance == view.distance_meters),
            )
            for distance in (PRACTICE_DISTANCE_RANGES[view.distance_category])
        ]
        super().__init__(
            placeholder="Select exact distance",
            options=options,
            row=3,
        )

    async def callback(self, interaction):
        self.practice_view.distance_meters = int(self.values[0])
        self.practice_view.rebuild_items()
        await interaction.response.edit_message(
            embed=(self.practice_view.build_embed()), view=self.practice_view
        )


class PracticeSetupView(discord.ui.View):
    def __init__(self, owner, opponent, context):
        super().__init__(timeout=180)
        self.owner = owner
        self.opponent = opponent
        self.context = context
        self.surface = "turf"
        self.venue = "Tokyo"
        self.distance_category = "medium"
        self.distance_meters = 2000
        self.rebuild_items()

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner.id:
            return True
        await interaction.response.send_message(
            "❌ Only the trainer creating this practice race can use this menu.",
            ephemeral=True,
        )
        return False

    def rebuild_items(self):
        self.clear_items()
        self.add_item(PracticeRacetrackSelect(self))
        self.add_item(PracticeSurfaceSelect(self))
        self.add_item(PracticeCategorySelect(self))
        self.add_item(PracticeDistanceSelect(self))
        send_button = discord.ui.Button(
            label="Send Practice Challenge",
            style=(discord.ButtonStyle.success),
            emoji="✅",
            row=4,
        )
        send_button.callback = self.send_challenge
        self.add_item(send_button)

    def build_embed(self):
        surface_text = "Turf" if self.surface == "turf" else "Dirt"
        surface_emoji = TURF_EMOJI if self.surface == "turf" else DIRT_EMOJI
        return discord.Embed(
            title="🏁 Practice Race Setup",
            description=(
                f"**Opponent:** "
                f"{self.opponent.mention}\n\n"
                f"**Racetrack:** {self.venue}\n"
                f"{surface_emoji} "
                f"**Surface:** "
                f"{surface_text}\n"
                f"**Distance:** "
                f"{self.distance_meters:,}m "
                f"({self.distance_category.title()})\n\n"
                "Choose the race settings, then "
                "send the practice challenge."
            ),
            color=discord.Color.blue(),
        )

    async def send_challenge(self, interaction):
        try:
            create_practice_challenge(
                challenger_id=self.owner.id,
                opponent_id=self.opponent.id,
                surface=self.surface,
                distance_meters=self.distance_meters,
                venue=self.venue,
                club_id=self.context.club_id,
                guild_id=self.context.guild_id,
                installation_id=self.context.installation_id,
            )
        except ValueError as error:
            await interaction.response.send_message(f"❌ {error}", ephemeral=True)
            return
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content=("✅ Practice challenge sent."), embed=None, view=self
        )
        surface_emoji = TURF_EMOJI if self.surface == "turf" else DIRT_EMOJI
        distance_emoji = {
            "sprint": SPRINT_EMOJI,
            "mile": MILE_EMOJI,
            "medium": MEDIUM_EMOJI,
            "long": LONG_EMOJI,
        }[self.distance_category]
        embed = discord.Embed(
            title="🏁 Practice Challenge",
            description=(
                f"{self.owner.mention} invited "
                f"{self.opponent.mention} "
                "to a practice race!\n\n"
                f"**Racetrack:** {self.venue}\n"
                f"{surface_emoji} "
                f"**Surface:** "
                f"{self.surface.title()}\n"
                f"{distance_emoji} "
                f"**Distance:** "
                f"{self.distance_meters:,}m "
                f"({self.distance_category.title()})\n\n"
                f"{self.opponent.mention} may use "
                "`!accept` or `!decline`."
            ),
            color=discord.Color.blue(),
        )
        embed.set_footer(text=("Practice challenge expires in 10 minutes."))
        await interaction.channel.send(embed=embed)


async def post_pending_weekly_reports(context):
    channel = get_installation_channel(context, "weekly_channel_id")
    if not channel:
        return
    weekly_reports = await asyncio.to_thread(
        load_weekly_reports, context.club_id, pending_only=True
    )
    for report_id in sorted(weekly_reports):
        report = weekly_reports[report_id]
        try:
            completed_at = weekly_period_completed_at(
                report.get("month"),
                report.get("week"),
            )
        except ValueError:
            print(f"[WEEKLY REPORTS] Invalid report period: {report_id}")
            continue
        if datetime.now(timezone.utc) < completed_at:
            continue
        claim_token = await asyncio.to_thread(
            claim_report_delivery, context.club_id, report_id
        )
        if claim_token is None:
            continue
        embed = discord.Embed(
            title=f"📊 Weekly Report - {report['week'].title()}",
            color=discord.Color.blue(),
        )
        embed.add_field(name="Month", value=report["month"], inline=False)
        embed.add_field(name="Club Rank", value=f"#{report['club_rank']}", inline=True)
        embed.add_field(name="Passes", value=str(report["passes"]), inline=True)
        embed.add_field(name="Warnings", value=str(report["warnings"]), inline=True)
        embed.add_field(name="Strikes", value=str(report["strikes"]), inline=True)
        if report["top_3"]:
            top_text = "\n".join(
                f"{i + 1}. {player['name']} ({player['fans']:,})"
                for i, player in enumerate(report["top_3"])
            )
            embed.add_field(name="🏆 Top 3", value=top_text, inline=False)
        overtime_ping = False
        overtime_role = None
        if report.get("overtime", False):
            try:
                overtime_role = channel.guild.get_role(int(context.member_role_id))
            except (TypeError, ValueError):
                overtime_role = None
            role_text = (
                overtime_role.mention
                if overtime_role is not None
                else "Member role is not configured; no notification was sent."
            )
            embed.add_field(
                name="⚠️ Overtime",
                value=(
                    f"{report.get('overtime_reason', 'Overtime activated')}\n"
                    f"{role_text}"
                ),
                inline=False,
            )
            overtime_ping = overtime_role is not None
        if report["warning_players"]:
            embed.add_field(
                name="🟨 Players with Warnings",
                value=format_player_mentions(channel.guild, report["warning_players"])[
                    :1024
                ],
                inline=False,
            )
        if report["strike_players"]:
            embed.add_field(
                name="🟥 Players with Strikes",
                value=format_player_mentions(channel.guild, report["strike_players"])[
                    :1024
                ],
                inline=False,
            )
        if report["flagged_players"]:
            embed.add_field(
                name="🚨 Flagged For Removal",
                value=format_player_mentions(channel.guild, report["flagged_players"])[
                    :1024
                ],
                inline=False,
            )
        set_uma_moe_footer(embed)
        try:
            if overtime_ping:
                message = await channel.send(
                    content=overtime_role.mention,
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions(
                        everyone=False,
                        users=False,
                        roles=[overtime_role],
                    ),
                )
            else:
                message = await channel.send(embed=embed)
        except Exception:
            await asyncio.to_thread(
                release_report_delivery, context.club_id, report_id, claim_token
            )
            raise
        await asyncio.to_thread(
            complete_report_delivery,
            context.club_id,
            report_id,
            claim_token,
            channel.id,
            message.id,
        )


async def post_pending_monthly_reports(context):
    channel = get_installation_channel(context, "monthly_channel_id")
    if not channel:
        print("[MONTHLY REPORTS] Monthly channel not found.")
        return
    monthly_reports = await asyncio.to_thread(
        load_monthly_reports, context.club_id, pending_only=True
    )
    for month in sorted(monthly_reports):
        report = monthly_reports[month]
        # Historical onboarding records exist for audit and economy rewards,
        # not to flood a freshly installed club with months of old reports.
        if report.get("suppress_delivery"):
            continue
        report_id = f"monthly-{month}"
        try:
            completed_at = monthly_period_completed_at(month)
        except ValueError:
            print(f"[MONTHLY REPORTS] Invalid report period: {month}")
            continue
        if datetime.now(timezone.utc) < completed_at:
            continue
        claim_token = await asyncio.to_thread(
            claim_report_delivery, context.club_id, report_id
        )
        if claim_token is None:
            continue
        # Resolve award names from the immutable report-period roster rather
        # than today's club roster. A leave, rejoin, transfer, or rename after
        # month end must not alter an old report while it waits to be posted.
        report_members = {
            str(member.get("viewer_id")): {
                "name": str(member.get("name") or "Unknown")
            }
            for member in report.get("economy_members", [])
            if member.get("viewer_id") is not None
        }
        awards = report.get("awards", {})
        mvp_data = awards.get("MVP", {})
        mvp_winner = get_player_name(mvp_data.get("winner"), report_members)
        mvp_runner_up = get_player_name(mvp_data.get("runner_up"), report_members)
        mvp_third = get_player_name(mvp_data.get("third"), report_members)
        fmvp = get_player_name(awards.get("FMVP"), report_members)
        rom = get_player_name(awards.get("ROM"), report_members)
        mip = get_player_name(awards.get("MIP"), report_members)
        cpom = get_player_name(awards.get("CPOM"), report_members)
        pom_data = awards.get("POM", {})
        pom_winner = get_player_name(pom_data.get("winner"), report_members)
        pom_fans = pom_data.get("fans", 0)
        pom_day = pom_data.get("day")
        strike_count = report.get("strike_count")
        if strike_count is None:
            strike_count_text = "Not tracked"
        else:
            strike_count_text = str(strike_count)
        embed = discord.Embed(
            title=(f"🏅 {context.club_name} Monthly Report"),
            description=(
                f"## {month}\nMonthly performance, awards, and discipline summary."
            ),
            color=discord.Color.gold(),
        )
        set_uma_moe_footer(embed)
        rank = report.get("club_rank")
        if rank is not None:
            tier = get_rank_tier(rank)
            icon = discord.File(
                os.path.join(BASE_DIR, "Rank Icons", f"{tier}.png"), filename="rank.png"
            )
        else:
            tier = None
            icon = None
        embed.add_field(
            name="🏆 Monthly Podium",
            value=(f"🥇 **{mvp_winner}**\n🥈 **{mvp_runner_up}**\n🥉 **{mvp_third}**"),
            inline=False,
        )
        embed.add_field(name="🔥 Finals MVP", value=f"**{fmvp}**", inline=True)
        embed.add_field(name="🌱 Rookie of the Month", value=f"**{rom}**", inline=True)
        embed.add_field(name="🚀 Most Improved Player", value=f"**{mip}**", inline=True)
        embed.add_field(
            name="👑 Clutch Player of the Month", value=f"**{cpom}**", inline=True
        )
        embed.add_field(
            name="⭐ Performance of the Month",
            value=(
                f"**{pom_winner}**\n"
                f"{pom_fans:,} fans"
                + (f" on Day {pom_day}" if pom_day is not None else "")
            ),
            inline=True,
        )
        embed.add_field(
            name="❌ Week 4 Strike Count",
            value=f"**{strike_count_text}**",
            inline=True,
        )
        strike_players = report.get("strike_players", [])
        if strike_players:
            embed.add_field(
                name="🟥 Week 4 Players With Strikes",
                value=format_player_mentions(channel.guild, strike_players)[:1024],
                inline=False,
            )
        flagged_players = report.get("flagged_players", [])
        if flagged_players:
            embed.add_field(
                name="🚨 Flagged After Week 4",
                value=format_player_mentions(channel.guild, flagged_players)[:1024],
                inline=False,
            )
        else:
            embed.add_field(
                name="✅ Removal Review",
                value=("No players are currently flagged for removal."),
                inline=False,
            )
        if rank is not None:
            embed.add_field(name="🏅 Club Rank", value=f"**#{rank}**", inline=False)
            embed.set_image(url="attachment://rank.png")
        else:
            embed.add_field(name="🏅 Club Rank", value="Not available", inline=False)
        try:
            if icon:
                message = await channel.send(file=icon, embed=embed)
            else:
                message = await channel.send(embed=embed)
        except Exception:
            await asyncio.to_thread(
                release_report_delivery, context.club_id, report_id, claim_token
            )
            raise
        await asyncio.to_thread(
            complete_report_delivery,
            context.club_id,
            report_id,
            claim_token,
            channel.id,
            message.id,
        )


def process_weekly_economy(context):
    weekly_reports = load_weekly_reports(context.club_id)
    summaries = process_pending_weekly_economy_rewards(
        weekly_reports,
        club_id=context.club_id,
    )
    for summary in summaries:
        if summary["skipped"]:
            print(
                "[WEEKLY ECONOMY] "
                f"{summary['report_id']} skipped: "
                f"{summary['skip_reason']}"
            )
            continue
        if (
            summary["quota_rewards"] == 0
            and summary["quota_penalties"] == 0
            and summary["placement_rewards"] == 0
        ):
            continue
        print(
            "[WEEKLY ECONOMY] "
            f"{summary['report_id']} | "
            f"rewards={summary['quota_rewards']} | "
            f"penalties={summary['quota_penalties']} | "
            f"placements={summary['placement_rewards']} | "
            f"distributed="
            f"{summary['total_positive_carats']:,} | "
            f"deducted="
            f"{summary['total_negative_carats']:,}"
        )


def process_monthly_economy(context):
    monthly_reports = load_monthly_reports(context.club_id)
    summaries = process_pending_monthly_economy_rewards(
        monthly_reports,
        club_id=context.club_id,
    )
    for summary in summaries:
        if summary["skipped"]:
            print(
                "[MONTHLY ECONOMY] "
                f"{summary['month']} skipped: "
                f"{summary['skip_reason']}"
            )
            continue
        print(
            "[MONTHLY ECONOMY] "
            f"{summary['month']} | "
            f"club-tier={summary['club_tier_rewards']} | "
            f"podium={summary['podium_rewards']} | "
            f"awards={summary['special_award_rewards']} | "
            f"distributed="
            f"{summary['total_carats_distributed']:,}"
        )


ura_league_locks: dict[int, asyncio.Lock] = {}


async def process_ura_league(context):
    """Serialize calendar advancement and report delivery for one club."""
    lock = ura_league_locks.setdefault(context.club_id, asyncio.Lock())
    async with lock:
        await _process_ura_league(context)


async def _process_ura_league(context):
    channel = get_installation_channel(context, "ura_league_channel_id")
    enabled = channel is not None
    await asyncio.to_thread(process_ura_calendar, enabled, club_id=context.club_id)
    if not enabled:
        return
    claim_token = f"{os.getpid()}:{time.time_ns()}"
    reports = await asyncio.to_thread(
        claim_pending_ura_reports,
        claim_token,
        club_id=context.club_id,
    )
    for index, report in enumerate(reports):
        embed = discord.Embed(
            title=f"🏆 URA League — {report['month_key']}",
            description=str(report["content"])[:4096],
            color=discord.Color.gold(),
        )
        try:
            await channel.send(embed=embed)
        except discord.HTTPException as error:
            print(f"[URA LEAGUE] Report failed: {error}")
            for unposted in reports[index:]:
                await asyncio.to_thread(
                    release_ura_report_claim,
                    unposted["report_key"],
                    claim_token,
                    club_id=context.club_id,
                )
            return
        await asyncio.to_thread(
            mark_ura_report_posted,
            report["report_key"],
            claim_token,
            club_id=context.club_id,
        )


async def run_sync_pipeline(log_prefix):
    """Run every sync stage without one failure blocking later reports."""
    contexts = [
        context
        for context in await asyncio.to_thread(list_club_contexts)
        if context.club_status in {"active", "ownership_review"}
        and context.installation_status in {"active", "ownership_review"}
    ]
    if not contexts:
        return "No active club installation is available.", []
    results = []
    errors = []
    for context in contexts:
        result, club_errors = await run_club_sync_pipeline(log_prefix, context)
        results.append(f"{context.club_name}: {result}")
        errors.extend(f"{context.club_name}: {error}" for error in club_errors)
    return "\n".join(results), errors


club_sync_locks: dict[int, asyncio.Lock] = {}


async def run_club_sync_pipeline(log_prefix, context):
    """Refresh one approved club without crossing installation boundaries."""
    lock = club_sync_locks.setdefault(context.club_id, asyncio.Lock())
    async with lock:
        return await _run_club_sync_pipeline(log_prefix, context)


async def _run_club_sync_pipeline(log_prefix, context):
    result = "Club data refresh was deferred."
    errors = []

    try:
        await update_history_async(
            circle_id=context.circle_id,
            club_id=context.club_id,
        )
    except Exception as error:
        errors.append(f"history refresh: {type(error).__name__}: {error}")
        print(f"[{log_prefix}] {errors[-1]}")

    try:
        stage_result = await run_sync_async(
            circle_id=context.circle_id,
            club_id=context.club_id,
            pass_quota=context.pass_quota,
            warning_quota=context.warning_quota,
        )
        if stage_result:
            result = stage_result
            refreshed_context = await asyncio.to_thread(
                get_club_context_by_club_id, context.club_id
            )
            if (
                refreshed_context is None
                or refreshed_context.club_status
                not in {"active", "ownership_review"}
                or refreshed_context.installation_status
                not in {"active", "ownership_review"}
            ):
                if refreshed_context is not None:
                    await announce_provider_archived_suspension(
                        refreshed_context
                    )
                return result, errors
            if stage_result == LIVE_SYNC_SUCCESS_MESSAGE:
                membership_changes = await asyncio.to_thread(
                    reconcile_synced_club_memberships, refreshed_context
                )
                if any(membership_changes.values()):
                    print(
                        "[CLUB MEMBERSHIPS] "
                        f"joined={membership_changes['joined']} | "
                        f"rejoined={membership_changes['rejoined']} | "
                        f"left={membership_changes['left']}"
                    )
                try:
                    displayed_support_summary = (
                        await sync_displayed_support_cards_for_club(
                            refreshed_context.club_id,
                            get_uma_moe_client(),
                        )
                    )
                    print(
                        "[DISPLAYED SUPPORT] "
                        f"eligible={displayed_support_summary['eligible']} | "
                        f"synced={displayed_support_summary['synced']} | "
                        f"changed={displayed_support_summary['changed']} | "
                        f"ignored={displayed_support_summary['ignored']} | "
                        f"errors={displayed_support_summary['errors']}"
                    )
                except Exception as error:
                    # A representative-card refresh may never undo an
                    # otherwise completed club sync or suppress its notices.
                    errors.append(
                        "displayed support refresh: "
                        f"{type(error).__name__}: {error}"
                    )
                    print(f"[{log_prefix}] {errors[-1]}")
                await announce_club_member_status_changes(refreshed_context)
    except Exception as error:
        errors.append(f"club sync: {type(error).__name__}: {error}")
        print(f"[{log_prefix}] {errors[-1]}")

    stages = (
        ("weekly economy", asyncio.to_thread, (process_weekly_economy, context)),
        ("monthly economy", asyncio.to_thread, (process_monthly_economy, context)),
        ("weekly reports", post_pending_weekly_reports, (context,)),
        ("monthly reports", post_pending_monthly_reports, (context,)),
    )
    for stage_name, callback, args in stages:
        try:
            await callback(*args)
        except Exception as error:
            errors.append(f"{stage_name}: {type(error).__name__}: {error}")
            print(f"[{log_prefix}] {errors[-1]}")
    try:
        await process_ura_league(context)
    except Exception as error:
        errors.append(f"URA League: {type(error).__name__}: {error}")
        print(f"[{log_prefix}] {errors[-1]}")
    if log_prefix != "MANUAL SYNC":
        await asyncio.to_thread(log_uma_moe_request_health, log_prefix)
    return result, errors


def log_uma_moe_request_health(log_prefix):
    health = request_health()
    print(
        f"[{log_prefix} ACTIVE CLUB PROVIDER REQUESTS] "
        f"last-minute={health['requests_last_minute']} | "
        f"last-day={health['requests_last_day']} | "
        f"unique-clubs={health['unique_clubs_last_day']}"
    )
    for alert in health["alerts"]:
        print(f"[UMA.MOE CAPACITY ALERT] {alert}")


def log_manual_sync_request_health():
    health = manual_sync_request_health()
    print(
        "[MANUAL SYNC REQUESTS] "
        f"last-minute={health['requests_last_minute']} | "
        f"last-day={health['requests_last_day']} | "
        f"unique-clubs={health['unique_clubs_last_day']}"
    )


async def auto_sync_body():
    if await asyncio.to_thread(maintenance_is_enabled):
        return "Maintenance mode is enabled; sync skipped.", []
    return await run_sync_pipeline("AUTO SYNC")


async def manual_sync_body(context):
    if await asyncio.to_thread(maintenance_is_enabled):
        return "Maintenance mode is enabled; sync skipped.", []
    return await run_club_sync_pipeline("MANUAL SYNC", context)


COMMAND_USAGE = {
    "clubapplication": "!clubapplication <Club ID> <Discord server ID>",
    "clubconfigure": (
        "!clubconfigure <Club ID> <officer role ID/none> <club channel ID/none> "
        "<game channel ID/none> "
        "<weekly channel ID> <monthly channel ID> <member-status channel ID> "
        "<URA channel ID/none> <pass quota> <warning quota>"
    ),
    "clubquota": "!clubquota <pass quota> <warning quota>",
    "clubpolicy": (
        "!clubpolicy <Club ID> <member role ID/none> <Week 5 on/off> "
        "<strikes to flag> <Week 1 overtime rank/none> "
        "<Week 2/none> <Week 3/none> <Week 4/none> <Week 5/none> "
        "<Fans Coverage on/off>"
    ),
    "clubverifydecision": (
        "!clubverifydecision <approve/reject> <Club ID>"
    ),
    "profile": "!profile <player name/Viewer ID>",
    "quota": "!quota <player name/Viewer ID>",
    "graph": "!graph [YYYY-MM] [player names/Viewer IDs]",
    "train": "!train <failure percentage>",
    "gacha": "!gacha <trainee/support> [banner number]",
    "banners": "!banners <trainee/support> [category]",
    "setnote": "!setnote <player name/Viewer ID> <note>",
    "removenote": "!removenote <player name/Viewer ID>",
    "excuse": "!excuse <player name/Viewer ID> [YYYY-MM-DD]",
    "unexcuse": "!unexcuse <player name/Viewer ID>",
    "linkplayer": "!linkplayer @user <club player name/Viewer ID>",
    "unlinkplayer": "!unlinkplayer <@user/player name/Viewer ID>",
    "inventory": "!inventory <trainee/support> [type/rarity]",
    "pull": "!pull <trainee/support> [banner number]",
    "selector": "!selector <trainee/support>",
    "starunlock": "!starunlock <trainee>",
    "equiptrainee": "!equiptrainee <slot> <trainee>",
    "unequiptrainee": "!unequiptrainee <slot>",
    "equipsupport": ("!equipsupport <trainee-slot> <deck-slot> <support> <LB>"),
    "unequipsupport": "!unequipsupport <trainee-slot> <deck-slot>",
    "supportinfo": "!supportinfo <support>",
    "uncap": "!uncap <support> [amount]",
    "challenge": "!challenge @user [wager]",
    "season": "!season [@user/standings]",
    "practice": "!practice @user",
    "equiptitle": "!equiptitle <title name>",
}


@bot.check
async def maintenance_command_check(ctx):
    if ctx.command and ctx.command.name == "maintenance":
        return True
    if await asyncio.to_thread(maintenance_is_enabled):
        raise discord_commands.CheckFailure("maintenance_mode")
    return True


@bot.check
async def club_context_command_check(ctx):
    command_name = getattr(getattr(ctx, "command", None), "name", None)
    if command_name == "maintenance":
        return True
    if (
        command_name in BOT_OWNER_SETUP_COMMANDS
        and BOT_OWNER_ID > 0
        and int(ctx.author.id) == BOT_OWNER_ID
    ):
        return True

    guild_id = getattr(getattr(ctx, "guild", None), "id", None)
    if command_name in PUBLIC_COMMANDS and (
        await asyncio.to_thread(get_club_context, guild_id)
    ) is None:
        return True
    try:
        context = await asyncio.to_thread(require_active_club_context, guild_id)
    except ClubAccessError as error:
        ctx.club_access_error = error.message
        raise discord_commands.CheckFailure("club_access") from error
    ctx.club_context = context

    allowed_channels = command_channel_ids(context, command_name)
    if (
        allowed_channels is not None
        and str(getattr(ctx.channel, "id", "")) not in allowed_channels
    ):
        ctx.club_access_error = (
            "Please use Tazuna-bot in this club's "
            f"{command_channel_label(command_name)}."
        )
        raise discord_commands.CheckFailure("club_access")
    return True


async def send_flagged_verification_alert(result):
    if BOT_OWNER_ID <= 0 or result.attempt_id is None:
        if result.attempt_id is not None:
            set_flagged_dm_status(result.attempt_id, "failed")
        return False
    try:
        owner = bot.get_user(BOT_OWNER_ID) or await bot.fetch_user(BOT_OWNER_ID)
        await owner.send(
            "🚩 **Club verification requires manual review**\n"
            f"Applicant: `{result.applicant_username}` "
            f"(`{result.applicant_discord_id}`)\n"
            f"Circle ID: `{result.circle_id}`\n"
            f"Leader Viewer ID: `{result.resolved_leader_viewer_id}`\n"
            f"Intended Discord server: `{result.intended_guild_id}`\n"
            f"Attempt ID: `{result.attempt_id}`\n"
            f"Recorded: `{utc_now_string()}`\n\n"
            "This grants no authority. Contact the applicant and record an "
            "explicit decision with `!clubverifydecision`."
        )
    except (discord.HTTPException, discord.Forbidden, discord.NotFound) as error:
        print(f"[CLUB VERIFY] Owner DM failed: {type(error).__name__}: {error}")
        set_flagged_dm_status(result.attempt_id, "failed")
        return False
    set_flagged_dm_status(result.attempt_id, "sent")
    return True


ownership_notice_lock = asyncio.Lock()


async def announce_pending_ownership_reviews():
    async with ownership_notice_lock:
        await _announce_pending_ownership_reviews()


async def _announce_pending_ownership_reviews():
    reviews = await asyncio.to_thread(claim_pending_ownership_review_notifications)
    for review in reviews:
        claim_token = review["notification_claim_token"]
        owner_sent = review["owner_notified_at"] is not None
        bot_owner_sent = review["bot_owner_notified_at"] is not None
        message = (
            "⚠️ **Club ownership review started**\n"
            f"Club: **{review['club_name']}** (`{review['circle_id']}`)\n"
            f"Discord server: `{review['guild_id']}`\n"
            f"Previous leader Viewer ID: `{review['previous_leader_viewer_id']}`\n"
            f"Current leader Viewer ID: `{review['detected_leader_viewer_id']}`\n"
            f"Detected: `{review['detected_at']}`\n\n"
            "Ordinary club data remains available, but owner-only controls are "
            "locked until the current in-game leader completes `/verify`."
        )
        old_owner_id = review["verified_owner_discord_id"]
        if not owner_sent and old_owner_id not in (None, ""):
            try:
                user = bot.get_user(int(old_owner_id)) or await bot.fetch_user(
                    int(old_owner_id)
                )
                await user.send(message)
                owner_sent = True
            except (ValueError, discord.HTTPException, discord.Forbidden, discord.NotFound):
                pass
        if not bot_owner_sent and BOT_OWNER_ID > 0:
            if str(BOT_OWNER_ID) == str(old_owner_id) and owner_sent:
                bot_owner_sent = True
            else:
                try:
                    user = bot.get_user(BOT_OWNER_ID) or await bot.fetch_user(
                        BOT_OWNER_ID
                    )
                    await user.send(message)
                    bot_owner_sent = True
                except (discord.HTTPException, discord.Forbidden, discord.NotFound):
                    pass
        await asyncio.to_thread(
            complete_ownership_review_notification,
            review["review_id"],
            claim_token,
            owner_sent=owner_sent,
            bot_owner_sent=bot_owner_sent,
        )


archive_notice_locks: dict[int, asyncio.Lock] = {}


async def announce_provider_archived_suspension(context):
    lock = archive_notice_locks.setdefault(context.club_id, asyncio.Lock())
    async with lock:
        await _announce_provider_archived_suspension(context)


async def _announce_provider_archived_suspension(context):
    """Privately notify each authorized recipient once, retrying failures."""
    recipient_ids = []
    for recipient_id in (context.verified_owner_discord_id, BOT_OWNER_ID):
        if recipient_id in (None, "", 0, "0"):
            continue
        normalized = str(recipient_id)
        if normalized not in recipient_ids:
            recipient_ids.append(normalized)

    message = (
        "⚠️ **Club installation suspended for review**\n"
        f"Club: **{context.club_name}** (`{context.circle_id}`)\n"
        f"Discord server: `{context.guild_id}`\n\n"
        "A fresh uma.moe response marked this club as archived, so "
        "Tazuna-bot suspended its installation. Club commands, scheduled "
        "reports, rewards, synchronization, and URA League processing are "
        "paused. No club history, member records, player progress, or "
        "installation settings were deleted.\n\n"
        "Please contact the official Tazuna-bot support server for review."
    )
    for recipient_id in recipient_ids:
        claim_token = (
            f"archive:{context.club_id}:{os.getpid()}:{time.time_ns()}:"
            f"{recipient_id}"
        )
        if not await asyncio.to_thread(
            claim_provider_archived_alert,
            context,
            recipient_id,
            claim_token,
        ):
            continue
        try:
            user = bot.get_user(int(recipient_id)) or await bot.fetch_user(
                int(recipient_id)
            )
            await user.send(message)
        except (
            ValueError,
            discord.HTTPException,
            discord.Forbidden,
            discord.NotFound,
        ) as error:
            await asyncio.to_thread(
                complete_provider_archived_alert,
                context,
                recipient_id,
                claim_token,
                sent=False,
                error=f"{type(error).__name__}: {error}",
            )
            print(
                "[CLUB ARCHIVE] Private alert failed for "
                f"{recipient_id}: {type(error).__name__}: {error}"
            )
            continue
        await asyncio.to_thread(
            complete_provider_archived_alert,
            context,
            recipient_id,
            claim_token,
            sent=True,
        )


async def announce_pending_provider_archived_suspensions():
    for context in await asyncio.to_thread(list_club_contexts):
        await announce_provider_archived_suspension(context)


if SUPPORT_GUILD_ID > 0:
    SUPPORT_GUILD_OBJECT = discord.Object(id=SUPPORT_GUILD_ID)

    @bot.tree.command(
        name="verify",
        description="Verify ownership of a pending Umamusume club.",
        guild=SUPPORT_GUILD_OBJECT,
    )
    @app_commands.describe(circle_id="The club's public in-game Club ID")
    async def verify_club(interaction: discord.Interaction, circle_id: str):
        if await asyncio.to_thread(maintenance_is_enabled):
            await interaction.response.send_message(
                MAINTENANCE_MESSAGE,
                ephemeral=True,
            )
            return
        if (
            interaction.guild_id != SUPPORT_GUILD_ID
            or interaction.channel_id != VERIFICATION_CHANNEL_ID
        ):
            await interaction.response.send_message(
                "That Club ID is invalid or is not available for verification.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        application = get_verification_application(circle_id)
        if application is None:
            await interaction.followup.send(
                "That Club ID is invalid or is not available for verification.",
                ephemeral=True,
            )
            return
        service = ClubVerificationService(get_uma_moe_client())
        try:
            result = await service.verify(
                circle_id,
                interaction.user.id,
                interaction.user.name,
                guild_available=verification_guild_is_available(application),
            )
        except ClubVerificationError as error:
            await interaction.followup.send(f"❌ {error.message}", ephemeral=True)
            return
        if result.notify_owner:
            await send_flagged_verification_alert(result)
        icon = "✅" if result.outcome == "verified" else "⚠️"
        await interaction.followup.send(
            f"{icon} {result.message}",
            ephemeral=True,
        )


_last_scenario_configuration_error = None
_scenario_notice_views_restored = False


def report_scenario_link_result(result, *, startup=False):
    global _last_scenario_configuration_error
    error = result.get("configuration_error")
    if error:
        if error != _last_scenario_configuration_error:
            print(f"[SCENARIO LINKS] Reconciliation skipped: {error}")
        _last_scenario_configuration_error = error
        return
    recovered = _last_scenario_configuration_error is not None
    _last_scenario_configuration_error = None
    scenario = result.get("scenario")
    if scenario and (startup or recovered or result.get("source_changed")):
        print(
            f"[SCENARIO LINKS] Global scenario: {scenario['name']} "
            f"(ID {scenario['id']}); links reconciled."
        )
    if result["changed_card_ids"]:
        print(
            f"[SCENARIO LINKS] Status changed for {result['changed_card_ids']}; "
            f"unequipped {result['unequipped_instances']} Pal/Group instance(s), "
            f"kept {result.get('retained_instances',0)} regular instance(s); "
            f"queued {result.get('notified_users',0)} trainer notice(s)."
        )


@bot.event
async def on_ready():
    global verification_commands_synced, startup_races_recovered, _scenario_notice_views_restored
    activity_text = (
        "Tracen Academy renovations" if await asyncio.to_thread(maintenance_is_enabled) else "uma.moe | !help"
    )
    await bot.change_presence(activity=discord.Game(name=activity_text))
    if not _scenario_notice_views_restored:
        await restore_scenario_notice_views(bot)
        _scenario_notice_views_restored = True
    if SUPPORT_GUILD_ID > 0 and not verification_commands_synced:
        try:
            await bot.tree.sync(guild=discord.Object(id=SUPPORT_GUILD_ID))
            verification_commands_synced = True
            print("[CLUB VERIFY] Support-server /verify command synchronized.")
        except discord.HTTPException as error:
            print(f"[CLUB VERIFY] Command synchronization failed: {error}")
    try:
        await ensure_support_notification_role_message()
        await ensure_running_style_role_message()
    except Exception as error:
        print(
            "[SUPPORT ROLES] Startup setup failed: "
            f"{type(error).__name__}: {error}"
        )
    for context in list_club_contexts():
        issues = validate_discord_installation(context)
        if not issues:
            continue
        print(
            f"[INSTALLATION {context.installation_id}] "
            + " | ".join(issues)
        )
    if not await asyncio.to_thread(maintenance_is_enabled):
        try:
            await announce_club_member_status_changes()
        except Exception as error:
            print(
                "[MEMBER STATUS] Startup reconciliation failed: "
                f"{type(error).__name__}: {error}"
            )
        try:
            await announce_pending_ownership_reviews()
        except Exception as error:
            print(
                "[CLUB VERIFY] Ownership-review alert failed: "
                f"{type(error).__name__}: {error}"
            )
    try:
        await announce_pending_provider_archived_suspensions()
    except Exception as error:
        print(
            "[CLUB ARCHIVE] Pending private alert failed: "
            f"{type(error).__name__}: {error}"
        )
    if not auto_sync.is_running():
        auto_sync.start()
    if not auto_update_gacha.is_running():
        auto_update_gacha.start()
    if not watch_scenario_links.is_running():
        watch_scenario_links.start()
    if not ura_league_clock.is_running():
        ura_league_clock.start()
    if not await asyncio.to_thread(maintenance_is_enabled):
        scenario_changes = await asyncio.to_thread(sync_scenario_link_changes)
        report_scenario_link_result(scenario_changes)
        await deliver_scenario_notices(bot)
        async with startup_recovery_lock:
            if not startup_races_recovered:
                cancelled_races = await asyncio.to_thread(
                    cancel_stale_active_races, started_before=startup_race_cutoff
                )
                startup_races_recovered = True
                if cancelled_races:
                    print(f"[RACES] Cancelled {cancelled_races} stale active race(s).")
    runtime_health.mark_discord_ready()
    log_event(
        OPERATIONS_LOGGER,
        "discord_ready",
        bot_user_id=getattr(bot.user, "id", None),
    )
    print(f"Logged in as {bot.user}")


@bot.event
async def on_disconnect():
    runtime_health.mark_discord_unavailable()
    log_event(OPERATIONS_LOGGER, "discord_disconnected", level=30)


@bot.event
async def on_resumed():
    restored = runtime_health.mark_discord_resumed()
    log_event(
        OPERATIONS_LOGGER,
        "discord_resumed",
        readiness_restored=restored,
    )


@bot.event
async def on_message(message):
    """Dispatch normal commands, with a helper-only official Support Server.

    The verification channel is deliberately slash-command-only.  ``/verify``
    interactions do not pass through this event, so every ordinary user
    message there is removed instead of becoming unattended channel noise.
    """
    if message.author.bot:
        return
    if (
        getattr(getattr(message, "guild", None), "id", None) == SUPPORT_GUILD_ID
        and getattr(getattr(message, "channel", None), "id", None)
        == VERIFICATION_CHANNEL_ID
    ):
        try:
            await message.delete()
        except discord.Forbidden:
            log_event(
                OPERATIONS_LOGGER,
                "verification_message_delete_forbidden",
                level=30,
                guild_id=SUPPORT_GUILD_ID,
                channel_id=VERIFICATION_CHANNEL_ID,
            )
        except discord.HTTPException as exc:
            log_event(
                OPERATIONS_LOGGER,
                "verification_message_delete_failed",
                level=30,
                guild_id=SUPPORT_GUILD_ID,
                channel_id=VERIFICATION_CHANNEL_ID,
                error=str(exc),
            )
        return
    if not support_server_prefix_command_is_allowed(message):
        return
    await bot.process_commands(message)


@bot.event
async def on_member_join(member):
    await announce_discord_member_change(member, joined=True)


@bot.event
async def on_member_remove(member):
    await announce_discord_member_change(member, joined=False)


@bot.event
async def on_member_update(before, after):
    if (
        after.bot
        or after.guild.id != SUPPORT_GUILD_ID
        or SUPPORTER_ROLE_ID <= 0
    ):
        return
    previous_role_ids = {role.id for role in before.roles}
    current_role_ids = {role.id for role in after.roles}
    if (
        SUPPORTER_ROLE_ID not in previous_role_ids
        and SUPPORTER_ROLE_ID in current_role_ids
    ):
        await announce_new_supporter(after)


@bot.event
async def on_command_error(ctx, error):
    if (
        isinstance(error, discord_commands.CheckFailure)
        and str(error) == "maintenance_mode"
    ):
        await ctx.send(MAINTENANCE_MESSAGE)
        return
    if (
        isinstance(error, discord_commands.CheckFailure)
        and str(error) == "club_access"
    ):
        await ctx.send(f"❌ {getattr(ctx, 'club_access_error', 'Access denied.')}")
        return
    if not is_bot_channel(ctx):
        return
    # A command was typed that does not exist.
    if isinstance(error, discord_commands.CommandNotFound):
        attempted_command = ctx.message.content.split()[0]
        await ctx.send(
            f"❌ There is no "
            f"`{attempted_command}` command.\n"
            "Use `!commands` to see the available commands."
        )
        return
    # A required argument was missing.
    if isinstance(error, discord_commands.MissingRequiredArgument):
        command_name = ctx.command.name if ctx.command else None
        usage = COMMAND_USAGE.get(command_name)
        if usage:
            await ctx.send(f"❌ Missing information.\nUsage: `{usage}`")
        else:
            await ctx.send("❌ This command is missing a required argument.")
        return
    # Too many arguments were supplied.
    if isinstance(error, discord_commands.TooManyArguments):
        command_name = ctx.command.name if ctx.command else None
        usage = COMMAND_USAGE.get(command_name)
        if usage:
            await ctx.send(f"❌ Too many arguments.\nUsage: `{usage}`")
        else:
            await ctx.send("❌ Too many arguments were provided.")
        return
    # Discord could not convert an argument
    # to the expected type.
    if isinstance(error, discord_commands.BadArgument):
        command_name = ctx.command.name if ctx.command else None
        usage = COMMAND_USAGE.get(command_name)
        if usage:
            await ctx.send(f"❌ One of the arguments is invalid.\nUsage: `{usage}`")
        else:
            await ctx.send("❌ One of the supplied arguments is invalid.")
        return
    if isinstance(error, discord_commands.CommandOnCooldown):
        remaining = error.retry_after
        minutes = int(remaining // 60)
        seconds = int(remaining % 60)
        if minutes:
            time_text = f"{minutes}m {seconds}s"
        else:
            time_text = f"{seconds}s"
        await ctx.send(
            "⏳ You're training too quickly!\n"
            f"Please wait **{time_text}** before training again."
        )
        return
    # Unexpected errors are still printed
    # so you can debug them.
    print(f"[COMMAND ERROR] {type(error).__name__}: {error}")
    await ctx.send("❌ Something went wrong while running that command.")


# auto_sync


@tasks.loop(minutes=5)
async def auto_sync():
    if await asyncio.to_thread(maintenance_is_enabled):
        print("[MAINTENANCE] Auto-sync skipped.")
        return
    result, errors = await auto_sync_body()
    runtime_health.record_job("auto_sync", not errors)
    if errors:
        print(
            f"[AUTO SYNC] Completed with {len(errors)} isolated issue(s).\n"
            + "\n".join(errors)
        )
    else:
        print(f"[AUTO SYNC] Success\n{result}")
    try:
        await announce_pending_ownership_reviews()
    except Exception as error:
        print(
            "[CLUB VERIFY] Ownership-review alert failed: "
            f"{type(error).__name__}: {error}"
        )
    try:
        await announce_pending_provider_archived_suspensions()
    except Exception as error:
        print(
            "[CLUB ARCHIVE] Pending private alert failed: "
            f"{type(error).__name__}: {error}"
        )


@auto_sync.before_loop
async def before_auto_sync():
    await bot.wait_until_ready()


@tasks.loop(minutes=5)
async def ura_league_clock():
    if await asyncio.to_thread(maintenance_is_enabled):
        return
    contexts = [
        context
        for context in await asyncio.to_thread(list_club_contexts)
        if context.club_status in {"active", "ownership_review"}
        and context.installation_status in {"active", "ownership_review"}
    ]
    succeeded = True
    for context in contexts:
        try:
            await process_ura_league(context)
        except Exception as error:
            succeeded = False
            print(
                "[URA LEAGUE] Calendar processing failed for "
                f"{context.club_name}: {error}"
            )
    runtime_health.record_job("ura_league_clock", succeeded)


@ura_league_clock.before_loop
async def before_ura_league_clock():
    await bot.wait_until_ready()


@tasks.loop(minutes=1)
async def watch_scenario_links():
    if await asyncio.to_thread(maintenance_is_enabled):
        return
    try:
        result = await asyncio.to_thread(sync_scenario_link_changes)
        report_scenario_link_result(result)
        await deliver_scenario_notices(bot)
    except Exception as error:
        print(f"[SCENARIO LINKS] Sync failed: {error}")


@watch_scenario_links.before_loop
async def before_watch_scenario_links():
    await bot.wait_until_ready()


# auto_update_gacha


@tasks.loop(hours=12)
async def auto_update_gacha():
    if await asyncio.to_thread(maintenance_is_enabled):
        print("[MAINTENANCE] Gacha update skipped.")
        return
    try:
        await asyncio.to_thread(update_gacha_data)
        runtime_health.record_job("gacha_update", True)
        print("[GACHA UPDATE] Success")
    except Exception as error:
        runtime_health.record_job("gacha_update", False)
        print(f"[GACHA UPDATE] Failed: {type(error).__name__}: {error}")


@auto_update_gacha.before_loop
async def before_auto_update_gacha():
    await bot.wait_until_ready()


# List of public commands


@bot.command(name="maintenance")
async def maintenance_command(ctx, state=None):
    if BOT_OWNER_ID <= 0:
        await ctx.send(
            "❌ Maintenance control is not configured. Set `owner_user_id` "
            "in `Discord Bot/config.json` or set the `BOT_OWNER_ID` "
            "environment variable."
        )
        return
    if int(ctx.author.id) != BOT_OWNER_ID:
        await ctx.send("❌ Only the bot owner can control maintenance mode.")
        return
    choice = str(state or "status").strip().lower()
    if choice == "status":
        status = "enabled" if await asyncio.to_thread(maintenance_is_enabled) else "disabled"
        await ctx.send(f"🛠️ Maintenance mode is currently **{status}**.")
        return
    if choice not in {"on", "off"}:
        await ctx.send("❌ Usage: `!maintenance <on/off/status>`")
        return
    enabled = choice == "on"
    await asyncio.to_thread(set_maintenance_mode, enabled, ctx.author.id)
    record_audit_event(
        "maintenance_mode_changed",
        context=context_for_command(ctx),
        actor_discord_id=ctx.author.id,
        target_type="bot_setting",
        target_id="maintenance_mode",
        details={"enabled": enabled},
    )
    activity_text = "Tracen Academy renovations" if enabled else "uma.moe | !help"
    await bot.change_presence(activity=discord.Game(name=activity_text))
    if enabled:
        await ctx.send(
            "🛠️ **Maintenance mode enabled.**\n"
            "Commands, interactions, automatic updates, and reports are paused."
        )
    else:
        await ctx.send(
            "✅ **Maintenance mode disabled.**\nTracen Academy is open again."
        )


@bot.command(name="clubapplication")
async def club_application_command(ctx, circle_id: str, guild_id: str):
    """Bot-owner pilot tool for creating a pending club application."""
    if BOT_OWNER_ID <= 0 or int(ctx.author.id) != BOT_OWNER_ID:
        await ctx.send("❌ Only the Tazuna-bot owner can create club applications.")
        return
    try:
        application = create_pending_application(
            circle_id,
            guild_id,
            ctx.author.id,
        )
    except (ClubVerificationError, ValueError) as error:
        message = getattr(error, "message", str(error))
        await ctx.send(f"❌ {message}")
        return
    guild = bot.get_guild(int(application["intended_guild_id"]))
    presence = "present" if guild is not None else "not currently present"
    await ctx.send(
        "✅ **Pending club application created.**\n"
        f"Circle ID: `{application['circle_id']}`\n"
        f"Intended Discord server: `{application['intended_guild_id']}`\n"
        f"Bot presence: **{presence}**\n\n"
        "The current in-game leader can now use `/verify` in the official "
        "verification channel. No club authority has been granted yet."
    )


@bot.command(name="clubconfigure")
async def club_configure_command(
    ctx,
    circle_id: str,
    officer_role_id: str,
    bot_channel_id: str,
    game_channel_id: str,
    weekly_channel_id: str,
    monthly_channel_id: str,
    member_status_channel_id: str,
    ura_league_channel_id: str,
    pass_quota: int,
    warning_quota: int,
):
    """Bot-owner pilot tool for configuring a verified installation."""
    if BOT_OWNER_ID <= 0 or int(ctx.author.id) != BOT_OWNER_ID:
        await ctx.send("❌ Only the Tazuna-bot owner can configure installations.")
        return
    application = get_verification_application(circle_id)
    if application is None or application["status"] != "verified":
        await ctx.send("❌ That club has not completed ownership verification.")
        return
    guild = bot.get_guild(int(application["intended_guild_id"]))
    if guild is None:
        await ctx.send("❌ Tazuna-bot is not present in the intended server.")
        return

    def optional_id(value):
        return None if str(value).strip().lower() in {"none", "off", "0"} else str(value)

    officer_role_id = optional_id(officer_role_id)
    bot_channel_id = optional_id(bot_channel_id)
    game_channel_id = optional_id(game_channel_id)
    ura_league_channel_id = optional_id(ura_league_channel_id)
    binding_errors = []
    if officer_role_id is not None:
        try:
            role = guild.get_role(int(officer_role_id))
        except ValueError:
            role = None
        if role is None:
            binding_errors.append("The officer role does not belong to that server.")
    for label, raw_channel_id in (
        ("bot-command", bot_channel_id),
        ("game-command", game_channel_id),
        ("weekly-report", weekly_channel_id),
        ("monthly-report", monthly_channel_id),
        ("member-status", member_status_channel_id),
        ("URA League", ura_league_channel_id),
    ):
        if raw_channel_id is None:
            continue
        try:
            channel = bot.get_channel(int(raw_channel_id))
        except ValueError:
            channel = None
        if channel is None or getattr(getattr(channel, "guild", None), "id", None) != guild.id:
            binding_errors.append(f"The {label} channel does not belong to that server.")
    if binding_errors:
        await ctx.send("❌ " + "\n".join(binding_errors))
        return

    context = get_club_context(guild.id)
    try:
        update_installation_configuration(
            context,
            ctx.author.id,
            officer_role_id=officer_role_id,
            bot_channel_id=bot_channel_id,
            game_channel_id=game_channel_id,
            weekly_channel_id=weekly_channel_id,
            monthly_channel_id=monthly_channel_id,
            member_status_channel_id=member_status_channel_id,
            ura_league_channel_id=ura_league_channel_id,
            pass_quota=pass_quota,
            warning_quota=warning_quota,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    context = get_club_context(guild.id)
    issues = validate_discord_installation(context)
    if issues:
        await ctx.send(
            "❌ Configuration was saved but remains pending because:\n"
            + "\n".join(f"• {issue}" for issue in issues)[:1700]
        )
        return
    set_installation_status(
        context,
        ctx.author.id,
        "active",
        reason="Verified pilot installation configured and validated.",
    )
    active_context = get_club_context(guild.id)
    await ctx.send(
        f"✅ **{application['club_name']}** is verified, configured, and active. "
        "Starting its one-time historical onboarding sync now."
    )
    sync_result, sync_errors = await run_club_sync_pipeline(
        "INITIAL ONBOARDING",
        active_context,
    )
    if sync_errors:
        await ctx.send(
            "⚠️ The installation is active, but part of its initial historical "
            "sync needs another automatic retry:\n"
            + "\n".join(f"• {error}" for error in sync_errors)[:1700]
        )
        return
    await ctx.send(f"✅ Initial club data sync complete. {sync_result}")


@bot.command(name="clubquota")
async def club_quota_command(ctx, pass_quota: int, warning_quota: int):
    """Update only this verified club's live quota thresholds."""
    context = context_for_command(ctx, require_active=True)
    if context is None:
        await ctx.send("❌ This command can only be used in an active club server.")
        return
    if not is_verified_club_owner(ctx):
        await ctx.send("❌ Only this club's verified owner can change quota thresholds.")
        return
    try:
        update_installation_quotas(
            context,
            ctx.author.id,
            pass_quota=pass_quota,
            warning_quota=warning_quota,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return

    warning_text = (
        "Disabled"
        if warning_quota >= pass_quota
        else f"{warning_quota:,}–{pass_quota - 1:,} fans"
    )
    await ctx.send(
        "✅ **Quota thresholds updated immediately.**\n"
        f"Pass: **{pass_quota:,}+** fans\n"
        f"Warning: **{warning_text}**\n"
        f"Strike: **Below {warning_quota:,}** fans"
    )


@bot.command(name="clubpolicy")
async def club_policy_command(
    ctx,
    circle_id: str,
    member_role_id: str,
    week5_enabled: str,
    strikes_to_flag: int,
    overtime_week1: str,
    overtime_week2: str,
    overtime_week3: str,
    overtime_week4: str,
    overtime_week5: str,
    fans_coverage_enabled: str,
):
    """Bot-owner pilot tool for club-specific operating policy."""
    if BOT_OWNER_ID <= 0 or int(ctx.author.id) != BOT_OWNER_ID:
        await ctx.send("❌ Only the Tazuna-bot owner can configure club policy.")
        return
    application = get_verification_application(circle_id)
    if application is None or application["status"] != "verified":
        await ctx.send("❌ That club has not completed ownership verification.")
        return
    guild = bot.get_guild(int(application["intended_guild_id"]))
    if guild is None:
        await ctx.send("❌ Tazuna-bot is not present in the intended server.")
        return

    def parse_toggle(value, label):
        normalized = str(value).strip().lower()
        if normalized in {"on", "true", "yes", "1", "enabled"}:
            return True
        if normalized in {"off", "false", "no", "0", "disabled"}:
            return False
        raise ValueError(f"{label} must be `on` or `off`.")

    def optional_positive_integer(value):
        normalized = str(value).strip().lower()
        if normalized in {"none", "off", "0"}:
            return None
        number = int(normalized)
        if number <= 0:
            raise ValueError("Overtime ranks must be positive or `none`.")
        return number

    normalized_member_role_id = (
        None
        if str(member_role_id).strip().lower() in {"none", "off", "0"}
        else str(member_role_id)
    )
    if normalized_member_role_id is not None:
        try:
            member_role = guild.get_role(int(normalized_member_role_id))
        except ValueError:
            member_role = None
        if member_role is None:
            await ctx.send("❌ The member role does not belong to that server.")
            return
    try:
        week5 = parse_toggle(week5_enabled, "Week 5 quota")
        fans_coverage = parse_toggle(
            fans_coverage_enabled,
            "Fans Coverage",
        )
        overtime_thresholds = tuple(
            optional_positive_integer(value)
            for value in (
                overtime_week1,
                overtime_week2,
                overtime_week3,
                overtime_week4,
                overtime_week5,
            )
        )
        context = get_club_context(guild.id)
        update_club_policy(
            context,
            ctx.author.id,
            member_role_id=normalized_member_role_id,
            week5_quota_enabled=week5,
            consecutive_strikes_to_flag=strikes_to_flag,
            overtime_rank_thresholds=overtime_thresholds,
            fans_coverage_enabled=fans_coverage,
        )
    except (TypeError, ValueError) as error:
        await ctx.send(f"❌ {error}")
        return
    await ctx.send(
        f"✅ **{application['club_name']}** policy was updated. "
        "Open quota periods will use it immediately; finalized weeks remain frozen."
    )


@bot.command(name="clubverifydecision")
async def club_verify_decision_command(ctx, decision: str, circle_id: str):
    """Record the bot owner's explicit decision for a FLAGGED application."""
    if BOT_OWNER_ID <= 0 or int(ctx.author.id) != BOT_OWNER_ID:
        await ctx.send("❌ Only the Tazuna-bot owner can decide manual reviews.")
        return
    normalized_decision = str(decision).strip().lower()
    if normalized_decision not in {"approve", "reject"}:
        await ctx.send("❌ Usage: `!clubverifydecision <approve/reject> <Club ID>`")
        return
    application = get_verification_application(circle_id)
    if application is None:
        await ctx.send("❌ That Club ID is invalid or is not available for verification.")
        return
    if normalized_decision == "approve":
        if not verification_guild_is_available(application):
            await ctx.send("❌ Tazuna-bot is not present in the intended server.")
            return
    try:
        result = decide_flagged_application(
            circle_id,
            ctx.author.id,
            approve=normalized_decision == "approve",
        )
    except (ClubVerificationError, ValueError) as error:
        message = getattr(error, "message", str(error))
        await ctx.send(f"❌ {message}")
        return
    try:
        applicant = bot.get_user(int(result["applicant_discord_id"])) or await bot.fetch_user(
            int(result["applicant_discord_id"])
        )
        await applicant.send(
            f"Your Tazuna-bot club verification for `{result['circle_id']}` "
            f"was **{result['decision']}** after manual review."
        )
    except (ValueError, discord.HTTPException, discord.Forbidden, discord.NotFound):
        pass
    await ctx.send(
        f"✅ Application `{result['circle_id']}` was **{result['decision']}**."
    )


@bot.command()
async def profile(ctx, *, player_name):
    if not is_bot_channel(ctx):
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    strikes_db = load_club_strikes(context.club_id)
    _month_key, history_db = get_latest_club_history_data(context.club_id)
    history_db = history_db or {}
    viewer_id, player = find_player(player_name, members_db)
    if not player:
        await ctx.send("Player not found.")
        return
    best_month_fans, best_month = get_player_best_club_month(
        viewer_id,
        context.club_id,
    )
    strike_data = strikes_db.get(str(viewer_id), {})
    awards = player["awards"]
    history_player = get_player_history(viewer_id, history_db)
    gains = {"today": 0, "week": 0, "month": 0}
    if history_player:
        gains = calculate_gains(history_player["daily_fans"], viewer_id, history_db)
    status = player["status"].title()
    if status == "Veteran":
        embed_color = discord.Color.gold()
    elif status == "New":
        embed_color = discord.Color.green()
    else:
        embed_color = discord.Color.red()
    embed = discord.Embed(
        title=f"🏇 {player['name']}",
        description=(f"**Viewer ID:** {viewer_id}\n**Status:** {status}"),
        color=embed_color,
    )
    embed.add_field(
        name="📋 Member Information",
        value=(
            f"📅 **Joined:** "
            f"{player.get('join_date') or 'Unknown'}\n"
            f"📝 **Notes:** "
            f"{player.get('officer_notes') or 'None'}"
        ),
        inline=False,
    )
    embed.add_field(
        name="📈 Club Fans",
        value=(f"**{player.get('career_fans_produced', 0):,}**"),
        inline=True,
    )
    embed.add_field(
        name="⚡ Club FPD",
        value=(f"**{player.get('career_fpd', 0):,.0f}**"),
        inline=True,
    )
    embed.add_field(
        name="🏆 Best Month",
        value=(f"**{best_month_fans:,}** ({best_month or 'N/A'})"),
        inline=True,
    )
    embed.add_field(name="🏆 MVP", value=f"{awards.get('MVP', 0):,}", inline=True)
    embed.add_field(name="🔥 FMVP", value=f"{awards.get('FMVP', 0):,}", inline=True)
    embed.add_field(name="⭐ POM", value=f"{awards.get('POM', 0):,}", inline=True)
    embed.add_field(name="🚀 MIP", value=f"{awards.get('MIP', 0):,}", inline=True)
    embed.add_field(name="👑 CPOM", value=f"{awards.get('CPOM', 0):,}", inline=True)
    embed.add_field(
        name="🌱 ROM", value=("Yes" if awards.get("ROM", False) else "No"), inline=True
    )
    embed.add_field(
        name="⚠️ Discipline Record",
        value=(
            f"**Total Strikes:** "
            f"{strike_data.get('total_strikes', 0)}\n"
            f"**Consecutive Strikes:** "
            f"{strike_data.get('consecutive_strikes', 0)}"
        ),
        inline=False,
    )
    set_uma_moe_footer(embed, "Tazuna-bot • Player Profile")
    await ctx.send(embed=embed, view=ProfileView(player["name"], gains))


@bot.command()
async def quota(ctx, *, player_name):
    if not is_bot_channel(ctx):
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    viewer_id, player = find_player(player_name, members_db)
    if not player:
        await ctx.send("❌ Player not found.")
        return
    week_number, week_start_index = get_current_quota_week(
        week5_enabled=context.week5_quota_enabled,
    )
    quota_day = effective_data_day()
    cycle_week = ((quota_day - 1) // 7) + 1
    day_of_cycle_week = ((quota_day - 1) % 7) + 1
    next_period_name, expiry_timestamp = get_quota_countdown(
        week5_enabled=context.week5_quota_enabled,
    )
    day_text = (
        f"{quota_day} • Week {cycle_week}, "
        f"Day {day_of_cycle_week}"
    )
    # Days 29–31 only have quota when the club enables Week 5.
    if week_number is None:
        embed = discord.Embed(
            title=(f"📅 {player['name']} — Quota"),
            description=(
                "## No active quota\n"
                f"📅 **Data Day:** {day_text}\n"
                f"⏳ **Time Until {next_period_name}:** "
                f"<t:{expiry_timestamp}:R>\n\n"
                "This club does not have an active quota for the "
                "remaining days of this month."
            ),
            color=discord.Color.blue(),
        )
        embed.add_field(
            name="Next quota",
            value=("Week 1 begins on the first day of next month."),
            inline=False,
        )
        set_uma_moe_footer(embed, "Tazuna-bot • Weekly Quota")
        await ctx.send(embed=embed)
        return
    _month_key, history_db = get_latest_club_history_data(context.club_id)
    if not history_db:
        await ctx.send("❌ Current history data could not be found.")
        return
    history_player = get_player_history(viewer_id, history_db)
    if not history_player:
        await ctx.send("❌ No current-month data was found for that player.")
        return
    current_gain = calculate_current_week_gain(
        history_player.get("daily_fans", []), week_start_index
    )
    period_key = effective_data_date().strftime("%Y-%m")
    policy = resolve_week_policy(context, period_key, week_number)
    pass_quota = policy.pass_quota
    warning_quota = policy.warning_quota
    remaining = max(0, pass_quota - current_gain)
    percentage = current_gain / pass_quota * 100 if pass_quota > 0 else 0
    progress_bar = make_progress_bar(current_gain, pass_quota)
    if player.get("excused", False):
        status_text = "😴 Excused"
        embed_color = discord.Color.blue()
    elif current_gain >= pass_quota:
        status_text = "✅ Pass quota reached!"
        embed_color = discord.Color.green()
    elif current_gain >= warning_quota:
        status_text = "🟨 Warning range"
        embed_color = discord.Color.gold()
    else:
        status_text = "🟥 Below warning quota"
        embed_color = discord.Color.red()
    if remaining == 0:
        remaining_text = "Complete — quota cleared 🎉"
    else:
        remaining_text = f"{remaining:,} fans"
    embed = discord.Embed(
        title=(f"📊 {player['name']} — Week {week_number} Quota"),
        description=(
            f"{progress_bar}\n"
            f"**{percentage:.1f}%** complete\n"
            f"📅 **Data Day:** {day_text}\n"
            f"⏳ **Time Until {next_period_name}:** "
            f"<t:{expiry_timestamp}:R>"
        ),
        color=embed_color,
    )
    embed.add_field(
        name="📈 Current Gain", value=f"**{current_gain:,}** fans", inline=True
    )
    embed.add_field(name="🎯 Pass Quota", value=f"**{pass_quota:,}** fans", inline=True)
    embed.add_field(name="⏳ Remaining", value=f"**{remaining_text}**", inline=True)
    embed.add_field(name="Current Status", value=status_text, inline=False)
    if policy.coverage_surcharge > 0:
        embed.add_field(
            name="Fans Coverage",
            value=(
                f"**+{policy.coverage_surcharge:,}** fans from "
                f"{policy.coverage_source_period_key} "
                f"{policy.coverage_source_week_key.title()}."
            ),
            inline=False,
        )
    if warning_quota >= pass_quota:
        threshold_text = (
            f"✅ Pass: **{pass_quota:,}+**\n"
            "🟨 Warning: **Disabled**\n"
            f"🟥 Strike: **Below {pass_quota:,}**"
        )
    else:
        threshold_text = (
            f"✅ Pass: **{pass_quota:,}+**\n"
            f"🟨 Warning: **{warning_quota:,}–{pass_quota - 1:,}**\n"
            f"🟥 Strike: **Below {warning_quota:,}**"
        )
    embed.add_field(
        name="Quota Thresholds",
        value=threshold_text,
        inline=False,
    )
    set_uma_moe_footer(
        embed,
        f"Tazuna-bot • Week {week_number} Quota Progress",
    )
    await ctx.send(embed=embed)


@bot.command()
async def club(ctx):
    if not is_bot_channel(ctx):
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    active_players = []
    left_players = []
    for player in members_db.values():
        if player.get("status", "").lower() == "left":
            left_players.append(player["name"])
        else:
            active_players.append(player["name"])
    active_players.sort()
    left_players.sort()
    active_text = "\n".join(f"• {name}" for name in active_players)
    left_text = "\n".join(f"• {name}" for name in left_players)
    if not left_text:
        left_text = "None"
    embed = discord.Embed(
        title="🏇 Club Roster",
        description=(f"**Total Active Players:** {len(active_players)}"),
        color=discord.Color.blue(),
    )
    embed.add_field(name="📋 Active Members", value=active_text[:1024], inline=False)
    embed.add_field(name="━━━━━━━━━━━━━━", value="\u200b", inline=False)
    embed.add_field(name="🚪 Former Members", value=left_text[:1024], inline=False)
    set_uma_moe_footer(embed)
    await ctx.send(embed=embed)


@bot.command()
async def graph(ctx, month_key=None, *, player_text=None):
    if not is_bot_channel(ctx):
        return
    context = context_for_command(ctx, require_active=True)
    history = load_club_history(context.club_id)
    if month_key is None:
        if not history:
            await ctx.send("❌ No historical data was found.")
            return
        month_key = sorted(history)[-1]
    try:
        datetime.strptime(month_key, "%Y-%m")
    except ValueError:
        await ctx.send(
            "❌ Invalid month format.\n"
            "Usage: `!graph YYYY-MM [player names/Viewer IDs]`"
        )
        return
    if month_key not in history:
        await ctx.send(f"❌ No historical data exists for `{month_key}`.")
        return
    members_db = load_club_members(context.club_id)
    selected_names = parse_graph_players(player_text, members_db)
    if selected_names is None:
        await ctx.send(
            "❌ One or more player names or Viewer IDs could not be matched.\n"
            "Usage: `!graph YYYY-MM [player names/Viewer IDs]`"
        )
        return
    history_data = history[month_key]
    graph_path, _ = create_member_graph(
        history_data, members_db, month_key, selected_names
    )
    if not graph_path:
        await ctx.send("❌ No matching active players had valid data for that month.")
        return
    if selected_names:
        title_names = ", ".join(selected_names)
        description = f"Showing: **{title_names}**"
    else:
        description = "Showing all active players."
    embed = discord.Embed(
        title=(f"📈 Member Progression — {month_key}"),
        description=description,
        color=discord.Color.blue(),
    )
    set_uma_moe_footer(embed)
    graph_file = discord.File(graph_path, filename="member_progression.png")
    embed.set_image(url=("attachment://member_progression.png"))
    try:
        await ctx.send(embed=embed, file=graph_file)
    finally:
        if os.path.isfile(graph_path):
            os.remove(graph_path)


class LeaderboardView(discord.ui.View):
    club_access_level = "installation"

    def __init__(self, owner_id, leaderboard_data):
        super().__init__(timeout=300)
        self.owner_id = owner_id
        self.leaderboard_data = leaderboard_data
        self.page = 0
        self.per_page = 10
        self.message = None
        self.update_buttons()

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            ("❌ Only the trainer who opened this leaderboard can use its buttons."),
            ephemeral=True,
        )
        return False

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if not self.message:
            return
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass

    def total_pages(self):
        return max(1, (len(self.leaderboard_data) + self.per_page - 1) // self.per_page)

    def build_embed(self):
        start = self.page * self.per_page
        end = start + self.per_page
        page_data = self.leaderboard_data[start:end]
        text = "\n".join(
            f"**{start + index + 1}.** {name} — **{gain:,}**"
            for index, (name, gain) in enumerate(page_data)
        )
        if not text:
            text = "No active players found."
        embed = discord.Embed(
            title="🏆 Monthly Leaderboard", description=text, color=discord.Color.gold()
        )
        set_uma_moe_footer(
            embed,
            f"Page {self.page + 1}/{self.total_pages()}",
        )
        return embed

    def update_buttons(self):
        self.previous_button.disabled = self.page == 0
        self.next_button.disabled = self.page >= self.total_pages() - 1

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.primary)
    async def previous_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if self.page > 0:
            self.page -= 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.primary)
    async def next_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if self.page < self.total_pages() - 1:
            self.page += 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)


@bot.command()
async def leaderboard(ctx):
    if not is_bot_channel(ctx):
        return
    context = context_for_command(ctx, require_active=True)
    _month_key, history_db = get_latest_club_history_data(context.club_id)
    history_db = history_db or {}
    members_db = load_club_members(context.club_id)
    leaderboard_data = []
    for member in history_db.get("members", []):
        viewer_id = str(member["viewer_id"])
        player_data = members_db.get(viewer_id, {})
        if player_data.get("status", "").lower() == "left":
            continue
        daily_fans = member.get("daily_fans", [])
        valid = [
            value for value in daily_fans if (isinstance(value, int) and value > 0)
        ]
        if len(valid) < 2:
            gain = 0
        else:
            gain = valid[-1] - valid[0]
        leaderboard_data.append((member["trainer_name"], gain))
    leaderboard_data.sort(key=lambda player: player[1], reverse=True)
    view = LeaderboardView(ctx.author.id, leaderboard_data)
    message = await ctx.send(embed=view.build_embed(), view=view)
    view.message = message


@discord_commands.cooldown(1, 30, discord_commands.BucketType.user)
@bot.command()
async def train(ctx, failure_rate_text=None):
    if not is_bot_channel(ctx):
        return
    if failure_rate_text is None:
        await ctx.send(
            "❌ Missing failure rate.\n"
            "Usage: `!train <failure percentage>`\n"
            "Example: `!train 12%`"
        )
        return
    cleaned_rate = failure_rate_text.strip().replace("%", "")
    try:
        failure_rate = float(cleaned_rate)
    except ValueError:
        await ctx.send(
            "❌ The failure rate must be a number "
            "between 0 and 100 percent.\n"
            "Example: `!train 12%`"
        )
        return
    if failure_rate < 0 or failure_rate > 100:
        await ctx.send("❌ The failure rate must be between 0 and 100 percent.")
        return
    success_chance = 100 - failure_rate
    # One-percent chance for Rogue Tazuna.
    rogue_tazuna = random.randint(1, 100) == 1
    roll = random.uniform(0, 100)
    normal_result = roll >= failure_rate
    if rogue_tazuna:
        # Rogue Tazuna deliberately gives
        # the opposite recommendation.
        succeeded = not normal_result
    else:
        succeeded = normal_result
    if rogue_tazuna:
        if succeeded:
            result_title = "🤨 ...TRAIN?"
            result_message = random.choice(
                [
                    "I know what the numbers say... but trust me on this one.",
                    "Today's your lucky day. I can feel it.",
                    "Statistics are just suggestions.",
                    "The voices are telling me it'll work.",
                    "Source: I made it up.",
                    "I've got a good feeling about this.",
                    "Math is temporary. Belief is forever.",
                    "Don't ask questions. Just click Train.",
                ]
            )
            embed_color = discord.Color.blurple()
            result_icon = "🎲"
        else:
            result_title = "🤨 ...DON'T TRAIN."
            result_message = random.choice(
                [
                    "I have a bad feeling about this one.",
                    "Call it intuition.",
                    "The vibes are... terrible.",
                    "Trust me. Just this once.",
                    "Something feels off.",
                    "The numbers disagree with me. I don't care.",
                    "My horse senses are tingling.",
                    "You can ignore me... but you'll regret it.",
                ]
            )
            embed_color = discord.Color.orange()
            result_icon = "🎲"
    else:
        if succeeded:
            if failure_rate == 0:
                result_message = "Of course it succeeded. There was no risk."
            elif failure_rate < 10:
                result_message = "Easy. That was barely a gamble."
            elif failure_rate < 30:
                result_message = "Nice. The odds were comfortably on your side."
            elif failure_rate < 50:
                result_message = "It worked! A little risky, but completely reasonable."
            elif failure_rate < 70:
                result_message = (
                    "Wait, it actually worked?! That was a dangerous click."
                )
            elif failure_rate < 90:
                result_message = (
                    "HOW DID THAT SUCCEED?! The training gods have blessed you."
                )
            elif failure_rate < 100:
                result_message = (
                    "IMPOSSIBLE. YOU ACTUALLY HIT IT. BUY A LOTTERY TICKET."
                )
            else:
                result_message = "This should not be possible."
            embed_color = discord.Color.green()
            result_title = "✅ TRAIN!"
            result_icon = "✨"
        else:
            if failure_rate < 10:
                result_message = (
                    "It failed at that percentage?! That is painfully unlucky."
                )
            elif failure_rate < 30:
                result_message = (
                    "Unfortunate. The odds were supposed to be on your side."
                )
            elif failure_rate < 50:
                result_message = "Nope. The risk caught up with you."
            elif failure_rate < 70:
                result_message = "Probably for the best. That was getting risky."
            elif failure_rate < 90:
                result_message = "Yeah... that was very likely to go badly."
            elif failure_rate < 100:
                result_message = "What did you expect?"
            else:
                result_message = "Absolutely not. That was guaranteed to fail."
            embed_color = discord.Color.red()
            result_title = "❌ DO NOT TRAIN"
            result_icon = "💥"
    embed = discord.Embed(
        title=(f"{result_icon} Training Decision"),
        description=(f"## {result_title}\n{result_message}"),
        color=embed_color,
    )
    embed.add_field(name="Failure Rate", value=(f"**{failure_rate:g}%**"), inline=True)
    embed.add_field(
        name="Success Chance", value=(f"**{success_chance:g}%**"), inline=True
    )
    embed.add_field(name="Roll", value=(f"**{roll:.2f}**"), inline=True)
    if rogue_tazuna:
        image_filename = "rogue.png"
        embed.set_footer(
            text=(
                "⚠️ Disclaimer: Tazuna experienced a temporary lapse "
                "in judgment. The Umamusume Racing Association and Tracen "
                "Academy accept absolutely no responsibility for whatever "
                "happens next."
            )
        )
    else:
        image_filename = "normal.png"
        embed.set_footer(text=random.choice(TRAIN_DISCLAIMERS))
    image_path = os.path.join(BASE_DIR, "Tazuna", image_filename)
    # If the artwork exists, attach it.
    # Otherwise, just send the embed normally.
    if os.path.isfile(image_path):
        image = discord.File(image_path, filename=image_filename)
        embed.set_thumbnail(url=f"attachment://{image_filename}")
        await ctx.send(embed=embed, file=image)
    else:
        await ctx.send(embed=embed)


@bot.command()
async def gacha(ctx, gacha_type=None, banner_number=None):
    if not is_bot_channel(ctx):
        return
    if gacha_type is None:
        await ctx.send(
            "❌ Missing gacha type.\n"
            "Usage: `!gacha <trainee/support> "
            "[banner number]`\n"
            "Examples:\n"
            "`!gacha trainee`\n"
            "`!gacha support 30`"
        )
        return
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        await ctx.send(
            "❌ Invalid gacha type.\n"
            "Choose either `trainee` or `support`.\n"
            "Usage: `!gacha <trainee/support> "
            "[banner number]`"
        )
        return
    total_banners = get_banner_count(normalized_type)
    parsed_banner_number = None
    if banner_number is not None:
        try:
            parsed_banner_number = int(banner_number)
        except ValueError:
            await ctx.send(
                "❌ The banner number must be "
                "a whole number.\n"
                f"Available {normalized_type} "
                f"banners: `1–{total_banners}`."
            )
            return
        if parsed_banner_number < 1 or parsed_banner_number > total_banners:
            await ctx.send(
                f"❌ {normalized_type.title()} "
                f"banner #{parsed_banner_number} "
                "does not exist.\n"
                f"Available banners: "
                f"`1–{total_banners}`."
            )
            return
    try:
        session = GachaSession(
            owner_id=ctx.author.id,
            gacha_type=normalized_type,
            banner_number=parsed_banner_number,
        )
    except Exception as error:
        print(f"[GACHA START ERROR] {type(error).__name__}: {error}")
        await ctx.send(
            "❌ The gacha data could not be loaded. "
            "Check that the latest GameTora data "
            "has been downloaded."
        )
        return
    view = GachaView(session)
    message = await ctx.send(embed=build_gacha_embed(session), view=view)
    view.message = message


@bot.command()
async def banners(
    ctx,
    gacha_type=None,
    *,
    category=None,
):
    if not is_bot_channel(ctx):
        return
    if gacha_type is None:
        await ctx.send(
            "❌ Missing gacha type.\n"
            "Usage: `!banners <trainee/support> [category]`\n"
            "Examples:\n"
            "`!banners trainee`\n"
            "`!banners support speed`\n"
            "`!banners support scenario link`"
        )
        return
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        await ctx.send(
            "❌ Invalid gacha type.\n"
            "Choose either `trainee` or `support`.\n"
            "Usage: `!banners <trainee/support> [category]`"
        )
        return
    category_filter = None
    if category:
        if normalized_type != "support":
            await ctx.send(
                "❌ Category filters are available for support banners only."
            )
            return
        category_filter = normalize_support_category_filter(category)
        if category_filter is None:
            await ctx.send(
                "❌ Unknown support category. Use `speed`, `stamina`, "
                "`power`, `guts`, `wit`, `pal`, `group`, or `scenario link`."
            )
            return
    try:
        banners_data = get_numbered_banners_newest_first(normalized_type)
        if normalized_type == "trainee":
            card_lookup = build_trainee_name_lookup()
        else:
            card_lookup = build_support_name_lookup()
        banner_entries = []
        for banner in banners_data:
            if category_filter:
                pickup_ids = get_banner_pickup_ids(banner)
                if not any(
                    support_matches_category(
                        support_id,
                        card_lookup.get(support_id, {}),
                        category_filter,
                    )
                    for support_id in pickup_ids
                ):
                    continue
            pickup_names = get_banner_pickup_names(banner, normalized_type, card_lookup)
            start_date, end_date = get_banner_dates(banner)
            banner_entries.append(
                {
                    "banner_number": banner["display_number"],
                    "pickup_names": pickup_names,
                    "start_date": start_date,
                    "end_date": end_date,
                }
            )
    except Exception as error:
        print(f"[BANNER LIST ERROR] {type(error).__name__}: {error}")
        await ctx.send(
            "❌ The banner list could not be loaded. "
            "Check that the latest GameTora data "
            "has been downloaded."
        )
        return
    if not banner_entries:
        await ctx.send(
            "❌ No banners were found"
            + (
                f" for the **{category_filter.title()}** category."
                if category_filter
                else "."
            )
        )
        return
    view = BannerListView(
        owner_id=ctx.author.id,
        gacha_type=normalized_type,
        banner_entries=banner_entries,
        category_filter=category_filter,
    )
    message = await ctx.send(embed=view.build_embed(), view=view)
    view.message = message


@bot.command()
async def help(ctx, topic=None):
    if not is_bot_channel(ctx):
        return
    for message in build_help_messages(topic, support_url=support_server_url()):
        if isinstance(message, discord.Embed):
            await ctx.send(embed=message)
        else:
            await ctx.send(message)


@bot.command(name="donate")
async def donate_command(ctx):
    if not is_bot_channel(ctx):
        return
    embed = discord.Embed(
        title="💛 Support Tazuna-bot",
        description=(
            "Tazuna-bot is a community project. Optional Ko-fi support helps "
            "cover its always-on hosting, database, backups, and continued "
            "development."
        ),
        color=discord.Color.gold(),
    )
    embed.add_field(
        name="🌟 $7 Monthly Membership",
        value=(
            "• An exclusive Supporter role in the official Support Server\n"
            "• Behind-the-scenes development updates\n"
            "• Early sneak peeks at upcoming features and content\n"
            "• A supporter space for suggestions and discussion\n"
            "• Helping keep Tazuna-bot reliable for every approved club"
        ),
        inline=False,
    )
    embed.add_field(
        name="🎁 Tips and One-Time Support",
        value=(
            "A one-time tip is always appreciated too—there is no pressure, "
            "and every contribution helps. Supporter benefits never provide "
            "in-game power, paid access to uma.moe data, or an advantage over "
            "other trainers."
        ),
        inline=False,
    )
    embed.add_field(
        name="☕ Ko-fi",
        value="[Support Rainsurge on Ko-fi](https://ko-fi.com/rainsurge)",
        inline=False,
    )
    embed.set_footer(text="Thank you for helping Tazuna-bot stay on the track. 🏇")
    await ctx.send(embed=embed)




@bot.command()
async def commands(ctx):
    if not is_bot_channel(ctx):
        return
    view = CommandsView(ctx.author.id)
    await ctx.send(embed=view.pages[0], view=view)


# List of officer-only command


@bot.command()
async def sync(ctx):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    context = context_for_command(ctx, require_active=True)
    record_audit_event(
        "manual_sync_requested",
        context=context,
        actor_discord_id=ctx.author.id,
        target_type="club",
        target_id=context.club_id,
        details={"requested_via": "discord_command"},
    )
    result, errors = await manual_sync_body(context)
    log_manual_sync_request_health()
    if errors:
        await ctx.send(
            "⚠️ Sync finished with isolated issues, but due report stages "
            "were still attempted.\n\n"
            + "\n".join(f"• {error}" for error in errors)[:1600]
        )
    else:
        await ctx.send(
            f"✅ Sync completed.\n\n{result}\n\n"
            "Data provided by [uma.moe](https://uma.moe/)."
        )


@bot.command()
async def setnote(ctx, *, command_text):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    viewer_id, player, note = find_player_with_remaining_text(
        command_text,
        members_db,
    )
    if not player:
        await ctx.send("❌ Player not found.\nUsage: `!setnote <player> <note>`")
        return
    if not note:
        await ctx.send(
            f"❌ You need to provide a note.\nUsage: `!setnote {player['name']} <note>`"
        )
        return
    if len(note) > 500:
        await ctx.send("❌ Officer notes cannot be longer than 500 characters.")
        return
    old_note = player.get("officer_notes", "").strip()
    player["officer_notes"] = note
    save_club_members(context.club_id, members_db)
    record_audit_event(
        "officer_note_set",
        context=context_for_command(ctx),
        actor_discord_id=ctx.author.id,
        target_type="viewer",
        target_id=viewer_id,
        details={"previous_length": len(old_note), "new_length": len(note)},
    )
    embed = discord.Embed(title="📝 Officer Note Updated", color=discord.Color.green())
    embed.add_field(name="Player", value=f"**{player['name']}**", inline=False)
    if old_note:
        embed.add_field(name="Previous Note", value=old_note[:1024], inline=False)
    embed.add_field(name="New Note", value=note[:1024], inline=False)
    embed.set_footer(text=f"Updated by {ctx.author.display_name}")
    await ctx.send(embed=embed)


@bot.command()
async def removenote(ctx, *, player_name):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    viewer_id, player = find_player(player_name, members_db)
    if not player:
        await ctx.send("❌ Player not found.")
        return
    player["officer_notes"] = ""
    save_club_members(context.club_id, members_db)
    record_audit_event(
        "officer_note_removed",
        context=context_for_command(ctx),
        actor_discord_id=ctx.author.id,
        target_type="viewer",
        target_id=viewer_id,
    )
    await ctx.send(f"✅ Note removed for {player['name']}")


@bot.command()
async def notes(ctx):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    notes_list = []
    for player in members_db.values():
        note = player.get("officer_notes", "").strip()
        if not note:
            continue
        notes_list.append((player.get("name", "Unknown"), note))
    notes_list.sort(key=lambda item: item[0].lower())
    if not notes_list:
        await ctx.send("📝 No officer notes found.")
        return
    text = "\n\n".join(f"**{name}:** {note}" for name, note in notes_list)
    embed = discord.Embed(
        title="📝 Officer Notes", description=text[:4096], color=discord.Color.blue()
    )
    embed.set_footer(
        text=(
            f"{len(notes_list)} player"
            + ("" if len(notes_list) == 1 else "s")
            + " with notes"
        )
    )
    await ctx.send(embed=embed)


@bot.command()
async def excuse(ctx, *, command_text=None):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    if not command_text:
        await ctx.send("❌ Usage: `!excuse <player> [YYYY-MM-DD]`")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    viewer_id, player, remaining_text = find_player_with_remaining_text(
        command_text,
        members_db,
    )
    if not player:
        await ctx.send("Player not found.")
        return
    start_date = remaining_text or None
    if start_date:
        try:
            parsed_date = datetime.strptime(start_date, "%Y-%m-%d")
        except ValueError:
            await ctx.send(
                "❌ Invalid date format.\nUsage: `!excuse <player> YYYY-MM-DD`"
            )
            return
        if parsed_date.date() < effective_data_date():
            await ctx.send("❌ The scheduled excuse date cannot be in the past.")
            return
    if start_date:
        future_excused = load_club_future_excuses(context.club_id)
        future_excused[str(viewer_id)] = start_date
        save_club_future_excuses(context.club_id, future_excused)
        record_audit_event(
            "excuse_scheduled",
            context=context_for_command(ctx),
            actor_discord_id=ctx.author.id,
            target_type="viewer",
            target_id=viewer_id,
            details={"start_date": start_date},
        )
        await ctx.send(f"✅ {player['name']} will become excused on {start_date}")
    else:
        player["excused"] = True
        save_club_members(context.club_id, members_db)
        record_audit_event(
            "excuse_granted",
            context=context_for_command(ctx),
            actor_discord_id=ctx.author.id,
            target_type="viewer",
            target_id=viewer_id,
        )
        await ctx.send(f"✅ {player['name']} is now excused")


@bot.command()
async def unexcuse(ctx, *, player_name):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    future_excused = load_club_future_excuses(context.club_id)
    viewer_id, player = find_player(player_name, members_db)
    if not player:
        await ctx.send("Player not found.")
        return
    player["excused"] = False
    if str(viewer_id) in future_excused:
        del future_excused[str(viewer_id)]
    save_club_members(context.club_id, members_db)
    save_club_future_excuses(context.club_id, future_excused)
    record_audit_event(
        "excuse_revoked",
        context=context_for_command(ctx),
        actor_discord_id=ctx.author.id,
        target_type="viewer",
        target_id=viewer_id,
    )
    await ctx.send(f"✅ {player['name']} is no longer excused")


@bot.command()
async def excused(ctx):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = load_club_members(context.club_id)
    future_excused = load_club_future_excuses(context.club_id)
    currently_excused = []
    for viewer_id, player in members_db.items():
        if player.get("excused", False):
            currently_excused.append(player.get("name", "Unknown"))
    currently_excused.sort(key=str.lower)
    scheduled_excused = []
    for viewer_id, start_date in future_excused.items():
        player = members_db.get(str(viewer_id), {})
        player_name = player.get("name", f"Unknown ({viewer_id})")
        scheduled_excused.append((start_date, player_name))
    scheduled_excused.sort(key=lambda item: (item[0], item[1].lower()))
    embed = discord.Embed(
        title="😴 Excused Players",
        description=("Current and scheduled excuse status."),
        color=discord.Color.blue(),
    )
    if currently_excused:
        current_text = "\n".join(f"• {name}" for name in currently_excused)
    else:
        current_text = "None"
    embed.add_field(
        name="✅ Currently Excused", value=current_text[:1024], inline=False
    )
    if scheduled_excused:
        scheduled_text = "\n".join(
            f"• **{name}** — starts {start_date}"
            for start_date, name in scheduled_excused
        )
    else:
        scheduled_text = "None"
    embed.add_field(
        name="📅 Excused Later On", value=scheduled_text[:1024], inline=False
    )
    embed.set_footer(
        text=(
            f"Current: {len(currently_excused)} • Scheduled: {len(scheduled_excused)}"
        )
    )
    await ctx.send(embed=embed)


@bot.command()
async def linkplayer(
    ctx,
    member: discord.Member = None,
    *,
    club_player_name=None,
):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    if member is None or not club_player_name:
        await ctx.send("❌ Usage: `!linkplayer @user <club player name/Viewer ID>`")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = await asyncio.to_thread(load_club_members, context.club_id)
    viewer_id, player = find_player(
        club_player_name,
        members_db,
    )
    if not player:
        await ctx.send("❌ Club player name or Viewer ID not found.")
        return
    if await asyncio.to_thread(active_membership_for_viewer, context.club_id, viewer_id) is None:
        await ctx.send("❌ That trainer is not an active member of this club.")
        return
    await asyncio.to_thread(get_or_create_player,
        user_id=member.id,
        display_name=member.display_name,
    )
    try:
        await asyncio.to_thread(link_player_identity, member.id, viewer_id, club_id=context.club_id)
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    await asyncio.to_thread(record_audit_event,
        "trainer_identity_linked",
        context=context,
        actor_discord_id=ctx.author.id,
        target_type="discord_user",
        target_id=member.id,
        details={"viewer_id": str(viewer_id)},
    )
    await ctx.send(
        f"✅ Linked {member.mention} to **{player['name']}** (Viewer ID `{viewer_id}`)."
    )


@bot.command()
async def unlinkplayer(ctx, *, target=None):
    if not is_officer(ctx):
        await ctx.send("❌ Officer only command.")
        return
    if target is None:
        await ctx.send(
            "❌ Usage:\n`!unlinkplayer @user`\n"
            "`!unlinkplayer <club player name/Viewer ID>`"
        )
        return
    #
    # First try resolving a Discord member.
    #
    member = None
    try:
        member = await discord_commands.MemberConverter().convert(ctx, target)
    except discord_commands.MemberNotFound:
        pass
    if member is not None:
        context = context_for_command(ctx, require_active=True)
        viewer_id = await asyncio.to_thread(get_linked_viewer_id, member.id)
        if await asyncio.to_thread(active_membership_for_viewer, context.club_id, viewer_id) is None:
            await ctx.send("❌ That account is not linked to this club.")
            return
        try:
            await asyncio.to_thread(unlink_player_identity, member.id,
                                    expected_viewer_id=viewer_id, club_id=context.club_id)
        except ValueError as error:
            await ctx.send(str(error))
            return
        await asyncio.to_thread(record_audit_event,
            "trainer_identity_unlinked",
            context=context,
            actor_discord_id=ctx.author.id,
            target_type="discord_user",
            target_id=member.id,
            details={"viewer_id": str(viewer_id)},
        )
        await ctx.send(f"✅ Removed the club identity link from {member.mention}.")
        return
    #
    # Otherwise treat the input as a club player name or Viewer ID.
    #
    context = context_for_command(ctx, require_active=True)
    members_db = await asyncio.to_thread(load_club_members, context.club_id)
    viewer_id, player = find_player(target, members_db)
    if not player:
        await ctx.send("❌ Club player name or Viewer ID not found.")
        return
    if await asyncio.to_thread(active_membership_for_viewer, context.club_id, viewer_id) is None:
        await ctx.send("❌ That trainer is not an active member of this club.")
        return
    linked_account = await asyncio.to_thread(get_linked_user_id, viewer_id)
    if linked_account is None:
        await ctx.send(f"❌ **{player['name']}** does not have a linked game account.")
        return
    try:
        await asyncio.to_thread(unlink_player_identity, linked_account,
                                expected_viewer_id=viewer_id, club_id=context.club_id)
    except ValueError as error:
        await ctx.send(str(error))
        return
    await asyncio.to_thread(record_audit_event,
        "trainer_identity_unlinked",
        context=context,
        actor_discord_id=ctx.author.id,
        target_type="discord_user",
        target_id=linked_account,
        details={"viewer_id": str(viewer_id)},
    )
    await ctx.send(f"✅ Removed the club identity link from **{player['name']}**.")


@bot.command()
async def linkedplayers(ctx):
    if not is_bot_channel(ctx):
        return
    if not is_officer(ctx):
        await ctx.send("❌ Only Officers and the verified club owner can use this command.")
        return
    context = context_for_command(ctx, require_active=True)
    members_db = await asyncio.to_thread(load_club_members, context.club_id)
    current_members = []
    for viewer_id, member_data in members_db.items():
        status = str(member_data.get("status", "")).strip().lower()
        #
        # Exclude former members.
        #
        if status == "left":
            continue
        current_members.append((str(viewer_id), member_data))
    linked_users = await asyncio.to_thread(list_linked_players)
    linked_discord_user_ids = set(linked_users.values())
    current_members.sort(key=lambda entry: str(entry[1].get("name", "")).lower())
    lines = []
    linked_count = 0
    for viewer_id, member_data in current_members:
        member_name = member_data.get("name") or f"Unknown ({viewer_id})"
        discord_user_id = linked_users.get(viewer_id)
        if discord_user_id is not None:
            linked_count += 1
            lines.append(f"✅ **{member_name}** — <@{discord_user_id}>")
        else:
            possible_matches = find_best_discord_matches(
                guild=ctx.guild,
                club_player_name=member_name,
                excluded_user_ids=(linked_discord_user_ids),
            )
            if possible_matches:
                match_mentions = ", ".join(
                    member.mention for member in possible_matches
                )
                lines.append(
                    f"❌ **{member_name}** — "
                    "Not linked\n"
                    f"↳ Possible Discord match"
                    f"{'es' if len(possible_matches) != 1 else ''}: "
                    f"{match_mentions}"
                )
            else:
                lines.append(f"❌ **{member_name}** — Not linked")
    if not lines:
        await ctx.send("❌ No current club members were found.")
        return
    #
    # Discord embed descriptions max out at 4096
    # characters, so split into pages.
    #
    pages = []
    current_page = []
    current_length = 0
    for line in lines:
        added_length = len(line) + 1
        if current_page and current_length + added_length > 3800:
            pages.append(current_page)
            current_page = []
            current_length = 0
        current_page.append(line)
        current_length += added_length
    if current_page:
        pages.append(current_page)
    for page_number, page_lines in enumerate(pages, start=1):
        embed = discord.Embed(
            title="🔗 Club Account Links",
            description="\n".join(page_lines),
            color=discord.Color.blue(),
        )
        embed.set_footer(
            text=(
                f"{linked_count}/{len(current_members)} linked"
                + (f" • Page {page_number}/{len(pages)}" if len(pages) > 1 else "")
            )
        )
        await ctx.send(embed=embed)


TEST_OUTING_STATE = {}


def get_test_outing_state(user_id):
    user_id = int(user_id)
    if user_id not in TEST_OUTING_STATE:
        TEST_OUTING_STATE[user_id] = {
            "fishing_coins": 0,
            "fish_inventory": {fish_key: 0 for fish_key in FISH_DEFINITIONS},
            "lifetime_caught": {fish_key: 0 for fish_key in FISH_DEFINITIONS},
            "total_fish_caught": 0,
            "perfect_casts": 0,
            "pending_session": None,
        }
    return TEST_OUTING_STATE[user_id]


class ReturnToAcademyButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Return to the Academy",
            emoji="🏫",
            style=discord.ButtonStyle.secondary,
            row=4,
        )

    async def callback(self, interaction):
        outing_view = self.view
        outing_view.returned_to_academy = True

        await interaction.response.defer()
        await interaction.edit_original_response(
            content=None,
            embed=build_outing_hub_embed(
                interaction.user,
                test_mode=outing_view.test_mode,
            ),
            view=OutingView(
                outing_view.owner_id,
                test_mode=outing_view.test_mode,
            ),
            attachments=[],
        )


class OutingOwnedView(discord.ui.View):
    def __init__(
        self,
        owner_id,
        *,
        timeout=300,
        test_mode=False,
        show_return=True,
    ):
        super().__init__(timeout=timeout)
        self.owner_id = int(owner_id)
        self.test_mode = bool(test_mode)
        self.returned_to_academy = False

        if show_return:
            self.add_item(ReturnToAcademyButton())

    async def interaction_check(self, interaction):
        return await interaction_belongs_to_owner(
            interaction,
            self.owner_id,
            message="This outing belongs to another trainer.",
        )

    async def on_error(self, interaction, error, item):
        """Keep an outing interaction from failing silently for its owner.

        Most outing buttons perform a database mutation after acknowledging the
        Discord interaction.  A broad view-level fallback means an unexpected
        database or rendering failure is visible to the player instead of
        looking like an inert button.
        """
        print(
            "[OUTING VIEW ERROR] "
            f"{type(item).__name__}: {type(error).__name__}: {error}"
        )
        message = (
            "❌ That outing action encountered an unexpected error. Please "
            "reopen the outing before trying again."
        )
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException as response_error:
            print(
                "[OUTING VIEW ERROR] Could not send the player-facing error: "
                f"{type(response_error).__name__}: {response_error}"
            )


class OutingReturnView(OutingOwnedView):
    pass


def build_outing_hub_embed(user, test_mode=False):
    if test_mode:
        test_state = get_test_outing_state(user.id)
        fishing_coins = test_state["fishing_coins"]
        fish_owned = sum(test_state["fish_inventory"].values())
    else:
        summary = get_outing_summary(user.id)
        fishing_coins = summary["fishing_coins"]
        fish_owned = summary["fish_owned"]
    embed = discord.Embed(
        title="🌤️ Tracen Outing" + (" — Test Mode" if test_mode else ""),
        description=(
            "Spend the day around Tracen with familiar faces. Perform to earn "
            "Fishing Coins, go fishing with Seiun Sky, study your collection, "
            "or sell your catches to Director Akikawa."
        ),
        color=discord.Color.teal(),
    )
    embed.add_field(
        name="🎣 Outing Resources",
        value=(f"**Fishing Coins:** {fishing_coins:,}\n**Fish Owned:** {fish_owned:,}"),
        inline=False,
    )
    embed.set_thumbnail(url=user.display_avatar.url)
    if test_mode:
        embed.set_footer(text="Test mode: each performance grants 10 Fishing Coins.")
    return embed


class FalconPerformanceView(OutingOwnedView):
    def __init__(self, owner_id, test_mode=False):
        super().__init__(
            owner_id,
            test_mode=test_mode,
            show_return=False,
        )
        self.used = False
    @discord.ui.button(
        label="Start",
        style=discord.ButtonStyle.success,
        row=0,
    )
    async def perform_button(self, interaction, button):
        await interaction.response.defer()
        if self.used:
            await interaction.edit_original_response(
                content="❌ This performance was already completed.",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        try:
            if self.test_mode:
                test_state = get_test_outing_state(self.owner_id)
                coins_awarded = 10
                test_state["fishing_coins"] += coins_awarded
                result = {
                    "coins_awarded": coins_awarded,
                    "fans_redeemed": (
                        coins_awarded * FANS_PER_FISHING_COIN
                    ),
                    "test_mode": True,
                }
            else:
                result = await asyncio.to_thread(claim_fishing_coins, self.owner_id)
        except ValueError as error:
            await interaction.edit_original_response(
                content=f"❌ {error}",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        except Exception as error:
            # The interaction has already been deferred.  Without this path a
            # database error leaves the Start button looking inert to the
            # player, even though the exception is only visible in server logs.
            print(
                "[OUTING PERFORMANCE ERROR] "
                f"{type(error).__name__}: {error}"
            )
            await interaction.edit_original_response(
                content=(
                    "❌ The performance could not be completed. No fans or "
                    "Fishing Coins were changed. Please try again."
                ),
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        self.used = True
        button.disabled = True
        hype = get_falcon_hype_level(result["fans_redeemed"])
        coin_count = int(result["coins_awarded"])
        embed = discord.Embed(
            title=hype["success_title"],
            description=(
                f'**Smart Falcon:** "{hype["dialogue"]}"\n\n'
                f"Smart Falcon gave you **{coin_count:,} Fishing Coin"
                f"{'s' if coin_count != 1 else ''}**!"
            ),
            color=discord.Color.magenta(),
        )
        gif_url = str(
            OUTING_ASSETS.get(hype["gif_asset_key"], "")
        ).strip()
        if gif_url:
            embed.set_image(url=gif_url)
        apply_outing_thumbnail(
            embed,
            "smart_falcon_racing_portrait_url",
        )
        await interaction.edit_original_response(
            content=None,
            embed=embed,
            view=OutingReturnView(
                self.owner_id,
                test_mode=self.test_mode,
            ),
            attachments=[],
        )
    @discord.ui.button(
        label="Cancel",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def cancel_button(self, interaction, button):
        self.returned_to_academy = True

        await interaction.response.defer()
        await interaction.edit_original_response(
            content=None,
            embed=build_outing_hub_embed(
                interaction.user,
                test_mode=self.test_mode,
            ),
            view=OutingView(
                self.owner_id,
                test_mode=self.test_mode,
            ),
            attachments=[],
        )


KOHAKU_WATER_LINES = (
    "Uh... the water around your float is getting all wobbly~?",
    "Eep—okay, that purple glow definitely wasn't there before.",
    "It's spreading from your line! Maybe we should reel in... or not~?",
    "Whoa, the whole fishing spot is turning into a glittery puddle!",
    "Tachyon's experiment is making the lake look really fancy... and really scary~!",
    "Wah... I can't even tell where the water ends anymore~!",
)


def format_kohaku_spread(board, selected_spot, radius):
    colors = list(board)
    center = selected_spot - 1
    start = max(0, center - radius)
    end = min(len(colors), center + radius + 1)

    for index in range(start, end):
        colors[index] = "purple"

    return format_fishing_board(colors)


def format_kohaku_fish_board(selected_spot, fish_emoji):
    squares = ["🟪"] * 15
    squares[selected_spot - 1] = fish_emoji
    return "\u2060".join(squares)


def build_kohaku_water_embed(board_text, dialogue, cast_text=None):
    description = f'{board_text}\n\n**Seiun Sky:** "{dialogue}"'
    if cast_text:
        description += f"\n\n{cast_text}"

    embed = discord.Embed(
        title="🎣 Seiun Sky's Catch",
        description=description,
        color=discord.Color.purple(),
    )
    apply_outing_thumbnail(embed, "seiun_sky_racing_portrait_url")
    return embed


class FishingSpotModal(discord.ui.Modal, title="Choose Fishing Spot"):
    spot = discord.ui.TextInput(
        label="Fishing spot",
        placeholder="Enter a number from 1 to 15...",
        required=True,
        max_length=2,
    )

    def __init__(self, owner_id, test_mode=False, source_message=None, *, session_id):
        super().__init__()
        self.owner_id = int(owner_id)
        self.test_mode = bool(test_mode)
        # A modal submission is a new interaction.  Retain the board message
        # that opened it so the result reliably replaces that board rather than
        # attempting to edit the modal's acknowledgement response.
        self.source_message = source_message
        self.session_id = str(session_id)
        self._deferred_ack_open = False

    async def interaction_check(self, interaction):
        return await interaction_belongs_to_owner(interaction, self.owner_id)

    async def _edit_fishing_message(self, interaction, **kwargs):
        if self.source_message is None:
            await interaction.edit_original_response(**kwargs)
            return

        await self.source_message.edit(**kwargs)
        if self._deferred_ack_open:
            self._deferred_ack_open = False
            try:
                await interaction.delete_original_response()
            except discord.HTTPException as error:
                # The board has already been updated.  The only possible
                # consequence is a short-lived ephemeral acknowledgement.
                print(
                    "[FISHING MODAL WARNING] Could not remove deferred "
                    f"acknowledgement: {type(error).__name__}: {error}"
                )

    async def _show_pending_trip_error(self, interaction, error):
        print(
            "[FISHING RESOLUTION ERROR] "
            f"{type(error).__name__}: {error}"
        )
        await self._edit_fishing_message(
            interaction,
            content=(
                "❌ The cast could not be resolved. Your active fishing trip "
                "is still waiting for a spot, so no extra Fishing Coins were "
                "spent. Please choose a spot again."
            ),
            embed=None,
            view=FishingBoardView(
                self.owner_id,
                test_mode=self.test_mode,
                session_id=self.session_id,
            ),
            attachments=[],
        )

    async def on_error(self, interaction, error):
        """Surface an unexpected modal failure instead of losing the cast."""
        print(
            "[FISHING MODAL ERROR] "
            f"{type(error).__name__}: {error}"
        )
        message = (
            "❌ The fishing result could not be displayed. If the board is "
            "still visible, choose a spot again; otherwise check your "
            "Fish-o-pedia before starting another trip."
        )
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException as response_error:
            print(
                "[FISHING MODAL ERROR] Could not send the player-facing error: "
                f"{type(response_error).__name__}: {response_error}"
            )

    async def on_submit(self, interaction):
        # A modal submit must be acknowledged as a channel-message defer.
        # The default deferred message update is unreliable for a modal opened
        # from a component and was leaving fishing boards unchanged.
        await interaction.response.defer(ephemeral=True, thinking=True)
        self._deferred_ack_open = True
        try:
            selected_spot = int(self.spot.value)
        except (TypeError, ValueError):
            await self._edit_fishing_message(
                interaction,
                content="❌ Enter a number from 1 to 15.",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        if selected_spot < 1 or selected_spot > 15:
            await self._edit_fishing_message(
                interaction,
                content="❌ Enter a number from 1 to 15.",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        try:
            if self.test_mode:
                test_state = get_test_outing_state(self.owner_id)
                session = test_state["pending_session"]
                if session is None or str(session.get("session_id")) != self.session_id:
                    await self._edit_fishing_message(
                        interaction,
                        content=("❌ You do not have an active test fishing trip."),
                        embed=None,
                        view=OutingReturnView(
                            self.owner_id,
                            test_mode=self.test_mode,
                        ),
                    )
                    return
                board = session["board"]
                square_color = board[selected_spot - 1]
                weights = FISHING_RARITY_WEIGHTS[square_color]
                total_weight = sum(int(value) for value in weights.values())
                roll = random.randint(1, total_weight)
                cumulative = 0
                rarity = None
                for rarity_name, weight in weights.items():
                    cumulative += int(weight)
                    if roll <= cumulative:
                        rarity = rarity_name
                        break
                fish_key = next(
                    key
                    for key, fish_data in FISH_DEFINITIONS.items()
                    if fish_data["rarity"] == rarity
                )
                fish = dict(FISH_DEFINITIONS[fish_key])
                perfect_color = "green" if session["coin_cost"] == 1 else "blue"
                perfect_cast = square_color == perfect_color
                test_state["fish_inventory"][fish_key] += 1
                test_state["lifetime_caught"][fish_key] += 1
                test_state["total_fish_caught"] += 1
                if perfect_cast:
                    test_state["perfect_casts"] += 1
                test_state["pending_session"] = None
                result = {
                    "coin_cost": session["coin_cost"],
                    "board": board,
                    "selected_spot": selected_spot,
                    "square_color": square_color,
                    "rarity": rarity,
                    "fish_key": fish_key,
                    "fish": fish,
                    "perfect_cast": perfect_cast,
                }
            else:
                try:
                    result = await asyncio.to_thread(
                        resolve_fishing_session, self.owner_id, selected_spot,
                        session_id=self.session_id,
                    )
                except ValueError as error:
                    await self._edit_fishing_message(
                        interaction,
                        content=f"❌ {error}",
                        embed=None,
                        view=OutingReturnView(
                            self.owner_id,
                            test_mode=self.test_mode,
                        ),
                    )
                    return
        except ValueError as error:
            await self._edit_fishing_message(
                interaction,
                content=f"❌ {error}",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        except Exception as error:
            await self._show_pending_trip_error(interaction, error)
            return

        try:
            await self._display_catch(interaction, result, selected_spot)
        except Exception as error:
            print(
                "[FISHING PRESENTATION ERROR] "
                f"{type(error).__name__}: {error}"
            )
            fish = result["fish"]
            await self._edit_fishing_message(
                interaction,
                content=(
                    "🎣 Your cast was completed, but its full result could not "
                    f"be displayed. **{fish['name']}** was added to your "
                    "Fish-o-pedia."
                ),
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
                attachments=[],
            )
            return

    async def _display_catch(self, interaction, result, selected_spot):
        fish = result["fish"]
        revealed = format_fishing_board(result["board"])
        square = SQUARE_EMOJIS[result["square_color"]]
        if result["fish_key"] == "kohaku_koi":
            tachyon = discord.Embed(
                title="🧪 An Unexpected Visitor...",
                description=(
                    "**Agnes Tachyon:** \"Oho? What impeccable timing! I've been looking "
                    'for somewhere to test my latest concoction..."\n\n'
                    "*Tachyon pours a suspicious potion into the water.*"
                ),
                color=discord.Color.purple(),
            )
            apply_outing_thumbnail(tachyon, "tachyon_racing_portrait_url")

            # No buttons during Tachyon's temporary event.
            await self._edit_fishing_message(
                interaction,
                embed=tachyon,
                view=None,
                attachments=[],
            )
            await asyncio.sleep(15)

            cast_text = (
                f"🎣 You cast at **Spot {selected_spot}** and landed on {square}."
            )
            await self._edit_fishing_message(
                interaction,
                embed=build_kohaku_water_embed(
                    revealed,
                    KOHAKU_WATER_LINES[0],
                    cast_text,
                ),
                view=None,
                attachments=[],
            )
            await asyncio.sleep(3)

            center = selected_spot - 1
            maximum_radius = max(center, 14 - center)

            for radius in range(maximum_radius + 1):
                dialogue = KOHAKU_WATER_LINES[
                    min(radius + 1, len(KOHAKU_WATER_LINES) - 1)
                ]
                await self._edit_fishing_message(
                    interaction,
                    embed=build_kohaku_water_embed(
                        format_kohaku_spread(
                            result["board"],
                            selected_spot,
                            radius,
                        ),
                        dialogue,
                    ),
                    view=None,
                    attachments=[],
                )
                await asyncio.sleep(3)

            await self._edit_fishing_message(
                interaction,
                embed=build_kohaku_water_embed(
                    "                         🎣\n"
                    + format_kohaku_fish_board(selected_spot, "𓆝"),
                    "There! Something just swam through the purple shimmer~!",
                ),
                view=None,
                attachments=[],
            )
            await asyncio.sleep(3)

            await self._edit_fishing_message(
                interaction,
                embed=build_kohaku_water_embed(
                    "                       🎣𓆞\n"
                    + format_kohaku_fish_board(selected_spot, "𓆞"),
                    "Ahaha, it looks like it's coming right up to us~!",
                ),
                view=None,
                attachments=[],
            )
            await asyncio.sleep(3)
        catch_board = revealed
        catch_dialogue = f'**Seiun Sky:** "Looks like we caught a **{fish["name"]}**~"'
        catch_color = discord.Color.blue()

        if result["fish_key"] == "kohaku_koi":
            catch_board = format_kohaku_fish_board(selected_spot, "𓆞")
            catch_dialogue = (
                "**Seiun Sky:** \"Whoa, a **Kohaku Koi**! Guess Tachyon's little "
                'experiment brought us a super fancy guest~!"'
            )
            catch_color = discord.Color.purple()
        embed = discord.Embed(
            title="🎣 Seiun Sky's Catch",
            description=(
                f"{catch_board}\n\n"
                f"🎣 You cast at **Spot {selected_spot}** and landed on {square}.\n\n"
                f"{catch_dialogue}\n\n"
                f"**{fish['name']} obtained!**"
            ),
            color=catch_color,
        )
        apply_outing_thumbnail(embed, "seiun_sky_racing_portrait_url")
        image_path = fish_image_path(PROJECT_ROOT, result["fish_key"])
        attachments = []
        if image_path.is_file():
            file = discord.File(str(image_path), filename=image_path.name)
            embed.set_image(url=f"attachment://{image_path.name}")
            attachments = [file]
        await self._edit_fishing_message(
            interaction,
            embed=embed,
            view=FishingCatchView(
                self.owner_id,
                result["coin_cost"],
                test_mode=self.test_mode,
            ),
            attachments=attachments,
        )


class FishingBoardView(OutingOwnedView):
    def __init__(self, owner_id, test_mode=False, *, session_id):
        super().__init__(owner_id, test_mode=test_mode)
        self.session_id = str(session_id)

    @discord.ui.button(
        label="Choose Fishing Spot", emoji="🎣", style=discord.ButtonStyle.primary
    )
    async def choose_spot(self, interaction, button):
        await interaction.response.send_modal(
            FishingSpotModal(
                self.owner_id,
                test_mode=self.test_mode,
                source_message=interaction.message,
                session_id=self.session_id,
            )
        )


def build_fishing_board_embed(user, session):
    embed = discord.Embed(
        title="🎣 Choose Where to Cast",
        description=(
            "Seiun Sky found a promising fishing spot. Pick a number from **1 to 15**.\n\n"
            f"{format_fishing_board()}"
        ),
        color=discord.Color.blue(),
    )
    embed.set_thumbnail(url=user.display_avatar.url)
    embed.set_footer(
        text=f"This trip cost {session['coin_cost']} Fishing Coin{'s' if session['coin_cost'] != 1 else ''}."
    )
    return embed


def start_outing_fishing_trip(owner_id, cost, test_mode=False):
    cost = int(cost)
    if not test_mode:
        return start_fishing_session(owner_id, cost)

    test_state = get_test_outing_state(owner_id)
    pending = test_state["pending_session"]
    if pending is not None:
        return pending
    if test_state["fishing_coins"] < cost:
        raise ValueError("You do not have enough test Fishing Coins.")

    test_state["fishing_coins"] -= cost
    board = ["black"] * 15
    if cost == 1:
        pattern = {
            -2: "red",
            -1: "yellow",
            0: "green",
            1: "yellow",
            2: "red",
        }
    else:
        pattern = {
            -3: "red",
            -2: "yellow",
            -1: "green",
            0: "blue",
            1: "green",
            2: "yellow",
            3: "red",
        }
    center_index = random.randrange(15)
    for offset, color in pattern.items():
        index = center_index + offset
        if 0 <= index < 15:
            board[index] = color
    pending = {
        "session_id": str(uuid.uuid4()),
        "coin_cost": cost,
        "board": board,
        "status": "pending",
    }
    test_state["pending_session"] = pending
    return pending


class FishingCoinChoiceView(OutingOwnedView):
    def __init__(self, owner_id, test_mode=False):
        super().__init__(owner_id, test_mode=test_mode)

        if self.test_mode:
            coins = get_test_outing_state(owner_id)["fishing_coins"]
        else:
            coins = get_fishing_coin_count(owner_id)

        self.one_coin.disabled = coins < 1
        self.two_coins.disabled = coins < 2

    async def start_trip(self, interaction, cost):
        await interaction.response.defer()
        try:
            if self.test_mode:
                session = start_outing_fishing_trip(self.owner_id, cost, test_mode=True)
            else:
                session = await asyncio.to_thread(start_fishing_session, self.owner_id, cost)
        except ValueError as error:
            await interaction.edit_original_response(
                content=f"❌ {error}",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        await interaction.edit_original_response(
            content=None,
            embed=build_fishing_board_embed(interaction.user, session),
            view=FishingBoardView(self.owner_id, test_mode=self.test_mode, session_id=session["session_id"]),
            attachments=[],
        )

    @discord.ui.button(label="1 Coin", emoji="🪙", style=discord.ButtonStyle.primary)
    async def one_coin(self, interaction, button):
        await self.start_trip(interaction, 1)

    @discord.ui.button(label="2 Coins", emoji="🪙", style=discord.ButtonStyle.success)
    async def two_coins(self, interaction, button):
        await self.start_trip(interaction, 2)


class FishingCatchView(OutingOwnedView):
    def __init__(self, owner_id, coin_cost, test_mode=False):
        super().__init__(owner_id, test_mode=test_mode)
        self.coin_cost = int(coin_cost)
        coin_label = "Coin" if self.coin_cost == 1 else "Coins"
        self.continue_fishing.label = (
            f"Continue Fishing — {self.coin_cost} {coin_label}"
        )

    @discord.ui.button(
        label="Continue Fishing",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def continue_fishing(self, interaction, button):
        await interaction.response.defer()
        try:
            if self.test_mode:
                session = start_outing_fishing_trip(self.owner_id, self.coin_cost, test_mode=True)
            else:
                session = await asyncio.to_thread(start_fishing_session, self.owner_id, self.coin_cost)
        except ValueError as error:
            await interaction.followup.send(
                f"❌ {error}",
                ephemeral=True,
            )
            return
        await interaction.edit_original_response(
            content=None,
            embed=build_fishing_board_embed(interaction.user, session),
            view=FishingBoardView(
                self.owner_id,
                test_mode=self.test_mode,
                session_id=session["session_id"],
            ),
            attachments=[],
        )


class FishopediaFishButton(discord.ui.Button):
    def __init__(self, parent, fish_key, row):
        fish_entry = get_fish_entry(parent.owner_id, fish_key)
        super().__init__(
            label=(
                FISH_DEFINITIONS[fish_key]["name"]
                if fish_entry["discovered"]
                else "???"
            ),
            style=discord.ButtonStyle.secondary,
            row=row,
        )
        self.parent_view = parent
        self.fish_key = fish_key

    async def callback(self, interaction):
        await interaction.response.defer()
        entry = get_fish_entry(self.parent_view.owner_id, self.fish_key)
        if entry["discovered"]:
            description = (
                f"**Rarity:** {entry['rarity'].title()}\n"
                f"**Owned:** {entry['quantity']:,}\n"
                f"**Total Caught:** {entry['lifetime_caught']:,}\n\n"
                f"**Sale Reward**\n{format_outing_rewards(entry['reward'])}\n\n"
                f"{entry['description']}"
            )
            title = f"📖 {entry['name']}"
        else:
            description = (
                f"**Rarity:** {entry['rarity'].title()}\n"
                f"**Sale Reward**\n{format_outing_rewards(entry['reward'])}\n\n"
                "❓ This fish has not been discovered yet."
            )
            title = "📖 ???"
        embed = discord.Embed(
            title=title, description=description, color=discord.Color.blue()
        )
        apply_outing_thumbnail(embed, "library_image_url")
        await interaction.edit_original_response(
            embed=embed,
            view=self.parent_view,
        )


class FishopediaView(OutingOwnedView):
    def __init__(self, owner_id):
        super().__init__(owner_id, timeout=600, show_return=False)
        for index, fish_key in enumerate(FISH_DEFINITIONS):
            self.add_item(FishopediaFishButton(self, fish_key, 0 if index < 3 else 1))


def build_fishopedia_home_embed():
    embed = discord.Embed(
        title="📖 Tazuna's Fish-o-pedia",
        description="**Tazuna:** Which page would you like to read about?",
        color=discord.Color.blue(),
    )
    apply_outing_thumbnail(embed, "library_image_url")
    return embed


def build_sell_fish_selection_embed():
    embed = discord.Embed(
        title="💰 Sell Fish to Director Akikawa",
        description=(
            '**Director Akikawa:** "Splendid! Which catch are you '
            'willing to part with?"'
        ),
        color=discord.Color.gold(),
    )
    apply_outing_thumbnail(embed, "akikawa_portrait_url")
    return embed


class SellResultView(OutingOwnedView):
    def __init__(self, owner_id):
        super().__init__(owner_id)

        # If the player just sold their final fish, only the existing
        # Return to the Academy button remains usable.
        self.continue_selling.disabled = not bool(
            get_fish_inventory(self.owner_id)
        )

    @discord.ui.button(
        label="Continue Selling",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def continue_selling(self, interaction, button):
        await interaction.response.defer()

        fish_rows = get_fish_inventory(self.owner_id)

        if not fish_rows:
            embed = discord.Embed(
                title="💰 Director Akikawa",
                description=(
                    '**Director Akikawa:** "Excellent spirit! Unfortunately... '
                    'you appear to have brought me no fish!"'
                ),
                color=discord.Color.gold(),
            )
            apply_outing_thumbnail(embed, "akikawa_portrait_url")

            await interaction.edit_original_response(
                content=None,
                embed=embed,
                view=OutingReturnView(self.owner_id),
                attachments=[],
            )
            return

        await interaction.edit_original_response(
            content=None,
            embed=build_sell_fish_selection_embed(),
            view=SellFishView(
                self.owner_id,
                fish_rows,
            ),
            attachments=[],
        )


class SellQuantityView(OutingOwnedView):
    def __init__(self, owner_id, fish_key):
        super().__init__(owner_id)
        self.fish_key = fish_key
        self.refresh()

    def refresh(self):
        entry = get_fish_entry(self.owner_id, self.fish_key)
        self.sell_five.disabled = entry["quantity"] < 5

    async def do_sale(self, interaction, quantity):
        await interaction.response.defer()
        try:
            result = await asyncio.to_thread(sell_fish, self.owner_id, self.fish_key, quantity)
        except ValueError as error:
            await interaction.edit_original_response(
                content=f"❌ {error}",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        embed = discord.Embed(
            title="💰 Fish Sold to Director Akikawa",
            description=(
                f"Sold **{result['quantity']:,}× {result['fish']['name']}**.\n\n"
                f"**Received**\n{format_outing_rewards(result['rewards'])}"
            ),
            color=discord.Color.gold(),
        )
        apply_outing_thumbnail(embed, "akikawa_portrait_url")
        await interaction.edit_original_response(
            embed=embed,
            view=SellResultView(self.owner_id),
        )

    @discord.ui.button(label="Sell 1", style=discord.ButtonStyle.primary)
    async def sell_one(self, interaction, button):
        await self.do_sale(interaction, 1)

    @discord.ui.button(label="Sell 5", style=discord.ButtonStyle.secondary)
    async def sell_five(self, interaction, button):
        await self.do_sale(interaction, 5)

    @discord.ui.button(label="Sell All", style=discord.ButtonStyle.success)
    async def sell_all(self, interaction, button):
        await interaction.response.defer()
        entry = get_fish_entry(self.owner_id, self.fish_key)
        try:
            result = await asyncio.to_thread(
                sell_fish, self.owner_id, self.fish_key, entry["quantity"],
            )
        except ValueError as error:
            await interaction.edit_original_response(
                content=f"❌ {error}",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        embed = discord.Embed(
            title="💰 Fish Sold to Director Akikawa",
            description=(
                f"Sold **{result['quantity']:,}× {result['fish']['name']}**.\n\n"
                f"**Received**\n{format_outing_rewards(result['rewards'])}"
            ),
            color=discord.Color.gold(),
        )
        apply_outing_thumbnail(embed, "akikawa_portrait_url")
        await interaction.edit_original_response(
            embed=embed,
            view=SellResultView(self.owner_id),
        )


class SellFishButton(discord.ui.Button):
    def __init__(self, parent, fish_row, row):
        super().__init__(
            label=f"{fish_row['name']} ×{fish_row['quantity']}",
            style=discord.ButtonStyle.secondary,
            row=row,
        )
        self.parent_view = parent
        self.fish_key = fish_row["fish_key"]

    async def callback(self, interaction):
        await interaction.response.defer()
        entry = get_fish_entry(self.parent_view.owner_id, self.fish_key)
        embed = discord.Embed(
            title=f"💰 Sell {entry['name']}",
            description=(
                f"You own **{entry['quantity']:,}**. How many would you like to give Director Akikawa?\n\n"
                f"**Reward per fish**\n{format_outing_rewards(entry['reward'])}"
            ),
            color=discord.Color.gold(),
        )
        apply_outing_thumbnail(embed, "akikawa_portrait_url")
        await interaction.edit_original_response(
            embed=embed,
            view=SellQuantityView(
                self.parent_view.owner_id,
                self.fish_key,
            ),
        )


class SellFishView(OutingOwnedView):
    def __init__(self, owner_id, fish_rows):
        super().__init__(owner_id)
        for index, row in enumerate(fish_rows):
            self.add_item(SellFishButton(self, row, 0 if index < 3 else 1))


class OutingView(OutingOwnedView):
    def __init__(self, owner_id, test_mode=False):
        super().__init__(
            owner_id,
            timeout=600,
            test_mode=test_mode,
            show_return=False,
        )

    @discord.ui.button(
        label="Perform With Smart Falcon",
        emoji="🎤",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def perform(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            status = await asyncio.to_thread(get_performance_status, self.owner_id, test_mode=self.test_mode)
        except ValueError as error:
            await interaction.edit_original_response(
                content=f"❌ {error}",
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        if (
            not status["test_mode"]
            and int(status["coins_available"]) <= 0
        ):
            await interaction.edit_original_response(
                content=(
                    "❌ Smart Falcon says the crowd has not grown enough "
                    "for a concert yet. You need at least "
                    f"{FANS_PER_FISHING_COIN:,} unredeemed fans."
                ),
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        if status["test_mode"]:
            value = "**Test Mode:** Unlimited fans\n**Fishing Coins available now:** 10"
        else:
            today = status["checkpoints"][-1]
            yesterday = (
                status["checkpoints"][-2]
                if len(status["checkpoints"]) > 1
                else None
            )
            value = (
                f"**Today's Fans:** {today['fan_gain']:,}\n"
                f"**Today Available:** {today['available_fans']:,}\n"
            )
            if yesterday is not None:
                value += (
                    f"\n**Yesterday's Fans:** {yesterday['fan_gain']:,}\n"
                    f"**Yesterday Available:** "
                    f"{yesterday['available_fans']:,}\n"
                )
            value += (
                f"\n**Already Used:** {status['redeemed_fans']:,}\n"
                f"**Total Available:** {status['available_fans']:,}\n\n"
                f"**Fishing Coins available now:** "
                f"{status['coins_available']:,}"
            )
        fans_used = (int(status["coins_available"]) * FANS_PER_FISHING_COIN)
        hype = get_falcon_hype_level(fans_used)
        hype_padding = {
            "mild": 9,
            "great": 5,
            "special": 2,
        }
        hype_display = (
            f"{'\u00A0' * 15}[Hype Level]\n"
            f"{'\u00A0' * (hype_padding[hype['key']] + 7)}"
            f"**{hype['display_name']}**\n"
            f"{'\u00A0' * 7}{hype['gauge']}"
        )
        embed = discord.Embed(
            title="🎤 Perform With Smart Falcon",
            description=(
                '**Smart Falcon:** "Let\'s put on an amazing show together! ☆"\n\n'
                + value
                + f"\n\nEvery **{FANS_PER_FISHING_COIN:,} fans** can be "
                "exchanged for one Fishing Coin.\n\n"
                "──────────────────\n\n"
                + hype_display
                + "\n\n**Ready to start the concert?**"
            ),
            color=discord.Color.magenta(),
        )
        apply_outing_thumbnail(embed, "smart_falcon_portrait_url")
        await interaction.edit_original_response(
            content=None,
            embed=embed,
            view=FalconPerformanceView(self.owner_id, self.test_mode),
        )

    @discord.ui.button(
        label="Go Fishing With Seiun Sky",
        emoji="🎣",
        style=discord.ButtonStyle.success,
        row=1,
    )
    async def fishing(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        if self.test_mode:
            test_state = get_test_outing_state(self.owner_id)
            pending = test_state["pending_session"]
            coins = test_state["fishing_coins"]
        else:
            pending = await asyncio.to_thread(get_pending_fishing_session, self.owner_id)
            coins = await asyncio.to_thread(get_fishing_coin_count, self.owner_id)
        if pending is not None:
            await interaction.edit_original_response(
                embed=build_fishing_board_embed(interaction.user, pending),
                view=FishingBoardView(self.owner_id, test_mode=self.test_mode, session_id=pending["session_id"]),
            )
            return
        embed = discord.Embed(
            title="🎣 Go Fishing With Seiun Sky",
            description=(
                "**Seiun Sky:** "
                '"Fishing time~ How many coins are we spending today?"\n\n'
                f"You have **{coins:,} Fishing Coins**.\n\n"
                "**🪙 1-Coin Trip**\n"
                "The hidden fishing area contains:\n"
                "🟥🟨🟩🟨🟥\n"
                "Landing on 🟩 gives the best odds available "
                "on a 1-Coin trip.\n\n"
                "**🪙🪙 2-Coin Trip**\n"
                "The lucky area is larger and contains:\n"
                "🟥🟨🟩🟦🟩🟨🟥\n"
                "It adds the exclusive 🟦 square, which has "
                "the best fishing odds possible.\n\n"
                "Squares outside the hidden pattern are ⬛ and "
                "use the normal lowest fishing odds."
            ),
            color=discord.Color.blue(),
        )
        apply_outing_thumbnail(embed, "seiun_sky_portrait_url")
        await interaction.edit_original_response(
            content=None,
            embed=embed,
            view=FishingCoinChoiceView(self.owner_id, test_mode=self.test_mode),
        )

    @discord.ui.button(
        label="View Fish-o-pedia",
        emoji="📖",
        style=discord.ButtonStyle.secondary,
        row=2,
    )
    async def library(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        try:
            await interaction.user.send(
                embed=build_fishopedia_home_embed(), view=FishopediaView(self.owner_id)
            )
        except discord.Forbidden:
            await interaction.edit_original_response(
                content=("❌ I couldn't DM you. Please enable DMs from this server."),
                embed=None,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        await interaction.edit_original_response(
            content="📬 Tazuna sent the Fish-o-pedia to your DMs.",
            embed=None,
            view=OutingReturnView(
                self.owner_id,
                test_mode=self.test_mode,
            ),
        )

    @discord.ui.button(
        label="Sell Fish to Director Akikawa",
        emoji="💰",
        style=discord.ButtonStyle.secondary,
        row=3,
    )
    async def sell(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        fish_rows = get_fish_inventory(self.owner_id)
        if not fish_rows:
            embed = discord.Embed(
                title="💰 Director Akikawa",
                description='**Director Akikawa:** "Excellent spirit! Unfortunately... you appear to have brought me no fish!"',
                color=discord.Color.gold(),
            )
            apply_outing_thumbnail(embed, "akikawa_portrait_url")
            await interaction.edit_original_response(
                content=None,
                embed=embed,
                view=OutingReturnView(
                    self.owner_id,
                    test_mode=self.test_mode,
                ),
            )
            return
        await interaction.edit_original_response(
            content=None,
            embed=build_sell_fish_selection_embed(),
            view=SellFishView(
                self.owner_id,
                fish_rows,
            ),
        )


# List of game commands


@bot.command()
async def items(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    item_rows = get_items(ctx.author.id)
    lines = []
    for row in item_rows:
        item_key = row["item_key"]
        held_definition = HELD_ITEM_DEFINITIONS.get(item_key)
        item_name = (
            held_definition["name"]
            if held_definition is not None
            else format_item_name(item_key)
        )
        item_line = f"• **{item_name}:** {row['quantity']:,}"
        if held_definition is not None:
            item_line += f"\n> {held_definition['description']}"
        lines.append(item_line)
    fish_rows = get_fish_inventory(ctx.author.id)
    if fish_rows:
        lines.append("")
        lines.append("**🐟 Fish**")
        for row in fish_rows:
            lines.append(f"• **{row['name']}:** {row['quantity']:,}")
    item_text = "\n".join(lines) if lines else "You do not own any items yet."
    embed = discord.Embed(
        title=(f"🎒 {ctx.author.display_name}'s Items"),
        description=item_text[:4096],
        color=discord.Color.blue(),
    )
    embed.set_footer(text="Held-item descriptions appear here and in !equipitem.")
    await ctx.send(embed=embed)


class InventoryPageModal(discord.ui.Modal, title="Go to Inventory Page"):
    page_number = discord.ui.TextInput(
        label="Page number",
        placeholder="Enter a page number...",
        required=True,
        max_length=4,
    )

    def __init__(self, inventory_view):
        super().__init__()
        self.inventory_view = inventory_view

    async def interaction_check(self, interaction):
        return await interaction_belongs_to_owner(
            interaction, self.inventory_view.owner_id
        )

    async def on_submit(self, interaction):
        try:
            requested_page = int(self.page_number.value)
        except ValueError:
            await interaction.response.send_message(
                "❌ Please enter a valid page number.", ephemeral=True
            )
            return
        total_pages = len(self.inventory_view.pages)
        if requested_page < 1 or requested_page > total_pages:
            await interaction.response.send_message(
                f"❌ Page must be between 1 and {total_pages}.", ephemeral=True
            )
            return
        self.inventory_view.page = requested_page - 1
        self.inventory_view.update_buttons()
        await interaction.response.edit_message(
            embed=(self.inventory_view.pages[self.inventory_view.page]),
            view=self.inventory_view,
        )


class InventoryView(discord.ui.View):
    def __init__(self, owner_id, pages):
        super().__init__(timeout=180)
        self.owner_id = int(owner_id)
        self.pages = pages
        self.page = 0
        self.update_buttons()

    def update_buttons(self):
        self.previous_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= len(self.pages) - 1

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This inventory belongs to another trainer.", ephemeral=True
        )
        return False

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary, emoji="◀️")
    async def previous_button(self, interaction, button):
        if self.page <= 0:
            await interaction.response.defer()
            return
        self.page -= 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)

    @discord.ui.button(label="Page", style=discord.ButtonStyle.primary, emoji="📄")
    async def page_button(self, interaction, button):
        await interaction.response.send_modal(InventoryPageModal(self))

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary, emoji="▶️")
    async def next_button(self, interaction, button):
        if self.page >= len(self.pages) - 1:
            await interaction.response.defer()
            return
        self.page += 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)


def build_inventory_pages(
    *,
    owner_name,
    inventory_type,
    trainee_rows,
    trainee_piece_rows,
    support_rows,
    trainee_lookup,
    support_lookup,
    team_rows,
    deck_rows,
    filter_label=None,
):
    entries = []
    #
    # Map equipped trainees to their team slots.
    #
    trainee_usage = {}
    team_slot_names = {}
    for team_row in team_rows:
        team_slot = int(team_row["slot_number"])
        trainee_card_id = team_row["trainee_card_id"]
        if trainee_card_id is None:
            team_slot_names[team_slot] = f"Team Slot {team_slot}"
            continue
        trainee_card_id = int(trainee_card_id)
        trainee_data = trainee_lookup.get(trainee_card_id, {})
        team_slot_names[team_slot] = trainee_data.get(
            "display_name", f"Team Slot {team_slot}"
        )
    for team_row in team_rows:
        trainee_card_id = team_row["trainee_card_id"]
        if trainee_card_id is None:
            continue
        trainee_usage[int(trainee_card_id)] = int(team_row["slot_number"])
    #
    # Map support cards to every place
    # they are currently allocated.
    #
    support_usage = {}
    for deck_row in deck_rows:
        support_id = deck_row["support_id"]
        if support_id is None:
            continue
        support_id = int(support_id)
        team_slot = int(deck_row["team_slot"])
        deck_slot = int(deck_row["deck_slot"])
        limit_break = int(deck_row["limit_break"])
        support_usage.setdefault(support_id, []).append(
            {"team_slot": team_slot, "deck_slot": deck_slot, "limit_break": limit_break}
        )
    if inventory_type == "trainee":
        piece_by_card = {
            int(row["card_id"]): int(row["quantity"])
            for row in trainee_piece_rows
        }
        collection_rows = [dict(row, owned=True) for row in trainee_rows]
        owned_card_ids = {int(row["card_id"]) for row in trainee_rows}
        collection_rows.extend(
            {
                "card_id": int(row["card_id"]),
                "star_pieces": int(row["quantity"]),
                "owned": False,
            }
            for row in trainee_piece_rows
            if int(row["card_id"]) not in owned_card_ids
        )
        collection_rows.sort(
            key=lambda row: trainee_inventory_sort_key(row, trainee_lookup)
        )
        unlocked_count = sum(bool(row["owned"]) for row in collection_rows)
        locked_count = len(collection_rows) - unlocked_count
        footer_count = f"{unlocked_count} unlocked"
        if locked_count:
            footer_count += f" • {locked_count} locked"
        for row in collection_rows:
            card_id = int(row["card_id"])
            card_data = trainee_lookup.get(card_id, {})
            display_name = card_data.get("display_name", f"Unknown Trainee ({card_id})")
            star_pieces = int(
                row.get("star_pieces", piece_by_card.get(card_id, 0))
            )
            if not row["owned"]:
                entries.append(
                    f"🔒 **{display_name}**\n"
                    f"Not unlocked • **{star_pieces:,} Star Pieces**"
                )
                continue
            equipped_slot = trainee_usage.get(card_id)
            if equipped_slot is not None:
                usage_text = f"\n✅ Equipped in **Team Slot {equipped_slot}**"
            else:
                usage_text = "\n⚪ Not currently equipped"
            entries.append(
                f"{TRAINEES_EMOJI} "
                f"**{display_name}**\n"
                f"{row['current_stars']}⭐ • "
                f"**{star_pieces:,} Star Pieces**"
                f"{usage_text}"
            )
        title = f"{TRAINEES_EMOJI} {owner_name}'s Trainees" + (
            f" — {filter_label}" if filter_label else ""
        )
        if filter_label == "Not Unlocked":
            empty_text = (
                "You do not have Star Pieces for any not-unlocked trainees."
            )
        elif filter_label:
            empty_text = "No unlocked trainees match that current Star Level."
        else:
            empty_text = "You do not own any trainees yet."
    else:
        support_rows = list(support_rows)
        displayed_rows = [
            row for row in support_rows if bool(row.get("is_displayed", False))
        ]
        owned_rows = [
            row for row in support_rows if not bool(row.get("is_displayed", False))
        ]
        owned_rows.sort(
            key=lambda row: (
                # 1. Highest rarity first
                -int(support_lookup.get(int(row["support_id"]), {}).get("rarity", 0)),
                # 2. Most copies first
                -int(row["copies_owned"]),
                # 3. Newest card first
                -int(row["support_id"]),
            )
        )

        def support_usage_text(support_id):
            usage_entries = support_usage.get(support_id, [])
            if not usage_entries:
                return "\n⚪ Not currently used"
            usage_lines = [
                (
                    f"✅ Used **{len(usage_entries)}** "
                    f"time"
                    f"{'s' if len(usage_entries) != 1 else ''}"
                )
            ]
            for usage in usage_entries:
                trainee_name = team_slot_names.get(
                    usage["team_slot"], f"Team Slot {usage['team_slot']}"
                )
                usage_lines.append(
                    f"• {trainee_name} — "
                    f"Deck Slot {usage['deck_slot']}, "
                    f"{format_limit_break(usage['limit_break'])}"
                )
            return "\n" + "\n".join(usage_lines)

        for row in displayed_rows:
            support_id = int(row["support_id"])
            card_data = support_lookup.get(support_id, {})
            rarity = int(card_data.get("rarity", 0))
            rarity_emoji = {1: R_EMOJI, 2: SR_EMOJI, 3: SSR_EMOJI}.get(
                rarity, SUPPORT_CARDS_EMOJI
            )
            display_name = card_data.get(
                "display_name", f"Unknown Support ({support_id})"
            )
            copies = int(row["copies_owned"])
            displayed_limit_break = int(row["displayed_limit_break"])
            maximum_lb = min(4, max(0, copies - 1))
            lb_display = "MLB" if maximum_lb == 4 else f"{maximum_lb}LB"
            owned_text = (
                f"\nAlso bot-owned: **{copies:,}** copies • Up to {lb_display}"
                if copies > 0
                else ""
            )
            entries.append(
                "📺 **Displayed Card**\n"
                f"{SUPPORT_CARDS_EMOJI} "
                f"**{display_name}**\n"
                f"{rarity_emoji} "
                f"{format_limit_break(displayed_limit_break)} • "
                "Available from the in-game Trainer profile"
                f"{owned_text}"
                f"{support_usage_text(support_id)}"
            )
        for row in owned_rows:
            support_id = int(row["support_id"])
            card_data = support_lookup.get(support_id, {})
            rarity = int(card_data.get("rarity", 0))
            rarity_emoji = {1: R_EMOJI, 2: SR_EMOJI, 3: SSR_EMOJI}.get(
                rarity, SUPPORT_CARDS_EMOJI
            )
            display_name = card_data.get(
                "display_name", f"Unknown Support ({support_id})"
            )
            copies = int(row["copies_owned"])
            maximum_lb = min(4, max(0, copies - 1))
            lb_display = "MLB" if maximum_lb == 4 else f"{maximum_lb}LB"
            entries.append(
                f"{SUPPORT_CARDS_EMOJI} "
                f"**{display_name}**\n"
                f"{rarity_emoji} "
                f"{copies:,} copies • "
                f"Up to {lb_display}"
                f"{support_usage_text(support_id)}"
            )
        title = f"{SUPPORT_CARDS_EMOJI} {owner_name}'s Support Cards" + (
            f" — {filter_label}" if filter_label else ""
        )
        empty_text = "You do not own any support cards yet."
        footer_count = f"{len(owned_rows)} owned"
        if displayed_rows:
            footer_count += f" • {len(displayed_rows)} displayed"
    if not entries:
        entries = [empty_text]
    entries_per_page = 5
    chunks = [
        entries[index : index + entries_per_page]
        for index in range(0, len(entries), entries_per_page)
    ]
    pages = []
    total_pages = len(chunks)
    for page_number, chunk in enumerate(chunks, start=1):
        embed = discord.Embed(
            title=title, description="\n\n".join(chunk), color=discord.Color.blue()
        )
        embed.set_footer(
            text=(f"Page {page_number}/{total_pages} • {footer_count}")
        )
        pages.append(embed)
    return pages


@bot.command()
async def inventory(
    ctx,
    inventory_type=None,
    *,
    filters=None,
):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if inventory_type is None:
        await ctx.send(
            "❌ Missing inventory type.\n"
            "Use:\n"
            "`!inventory trainee [current stars/0]`\n"
            "`!inventory support [type] [rarity]`"
        )
        return
    inventory_type = inventory_type.strip().lower()
    aliases = {
        "trainee": "trainee",
        "trainees": "trainee",
        "support": "support",
        "supports": "support",
    }
    inventory_type = aliases.get(inventory_type)
    if inventory_type is None:
        await ctx.send(
            "❌ Invalid inventory type.\n"
            "Use:\n"
            "`!inventory trainee [0-5]`\n"
            "`!inventory support [type] [R/SR/SSR]`"
        )
        return
    try:
        support_category, rarity_filter = parse_inventory_filters(
            inventory_type,
            filters,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    trainee_lookup = build_trainee_name_lookup()
    support_lookup = build_support_name_lookup()
    trainee_rows = await asyncio.to_thread(get_trainee_inventory, ctx.author.id)
    trainee_piece_rows = await asyncio.to_thread(get_star_piece_inventory, ctx.author.id)
    support_rows = await asyncio.to_thread(get_support_inventory, ctx.author.id)
    filter_label = None
    if inventory_type == "trainee" and rarity_filter is not None:
        trainee_rows, trainee_piece_rows = filter_trainee_inventory(
            trainee_rows,
            trainee_piece_rows,
            rarity_filter,
        )
        filter_label = (
            "Not Unlocked"
            if rarity_filter == 0
            else f"{rarity_filter}★ Current"
        )
    elif inventory_type == "support":
        if support_category is not None:
            support_rows = [
                row
                for row in support_rows
                if support_matches_category(
                    int(row["support_id"]),
                    support_lookup.get(int(row["support_id"]), {}),
                    support_category,
                )
            ]
        if rarity_filter is not None:
            support_rows = [
                row
                for row in support_rows
                if int(
                    support_lookup.get(
                        int(row["support_id"]),
                        {},
                    ).get("rarity", 0)
                )
                == rarity_filter
            ]
        labels = []
        if support_category:
            labels.append(support_category.title())
        if rarity_filter:
            labels.append({1: "R", 2: "SR", 3: "SSR"}[rarity_filter])
        filter_label = " • ".join(labels) or None
    team_rows = await asyncio.to_thread(get_team, ctx.author.id)
    deck_rows = await asyncio.to_thread(get_support_decks, ctx.author.id)
    pages = build_inventory_pages(
        owner_name=(ctx.author.display_name),
        inventory_type=(inventory_type),
        trainee_rows=(trainee_rows),
        trainee_piece_rows=(trainee_piece_rows),
        support_rows=(support_rows),
        trainee_lookup=(trainee_lookup),
        support_lookup=(support_lookup),
        team_rows=(team_rows),
        deck_rows=(deck_rows),
        filter_label=filter_label,
    )
    view = InventoryView(ctx.author.id, pages)
    await ctx.send(embed=pages[0], view=(view if len(pages) > 1 else None))


@bot.command()
async def gameprofile(ctx, *, player_name=None):
    if not is_bot_channel(ctx):
        return
    if player_name is None:
        player = await require_linked_game_player(ctx)
        if player is None:
            return
        target_user_id = ctx.author.id
        target_display_name = ctx.author.display_name
    else:
        context = context_for_command(ctx, require_active=True)
        _viewer_id, club_player, game_player = await asyncio.to_thread(
            find_game_player_by_club_name, player_name,
            context.club_id,
        )
        if club_player is None:
            await ctx.send("❌ Club player name or Viewer ID not found.")
            return
        if game_player is None:
            await ctx.send(
                f"❌ **{club_player['name']}** does not have a linked game account."
            )
            return
        target_user_id = int(game_player["user_id"])
        target_display_name = club_player["name"]
        player = game_player
    balance_amount = await asyncio.to_thread(get_balance, target_user_id)
    trainee_rows = await asyncio.to_thread(get_trainee_inventory, target_user_id)
    support_rows = await asyncio.to_thread(get_support_inventory, target_user_id)
    owned_support_count = sum(
        1
        for row in support_rows
        if int(row["copies_owned"]) > 0
        or int(row["crystal_uncaps_used"]) > 0
    )
    displayed_support_count = sum(
        1 for row in support_rows if bool(row.get("is_displayed", False))
    )
    team_rows = await asyncio.to_thread(get_team, target_user_id)
    deck_rows = await asyncio.to_thread(get_support_decks, target_user_id)
    trainee_lookup = build_trainee_name_lookup()
    deck_by_team_slot = {1: [], 2: [], 3: []}
    for deck_row in deck_rows:
        team_slot = int(deck_row["team_slot"])
        if deck_row["support_id"] is None:
            continue
        deck_by_team_slot[team_slot].append(deck_row)
    team_lines = []
    for team_row in team_rows:
        slot = int(team_row["slot_number"])
        card_id = team_row["trainee_card_id"]
        if card_id is None:
            team_lines.append(f"**Slot {slot}:** Empty")
            continue
        trainee_data = trainee_lookup.get(int(card_id), {})
        trainee_name = trainee_data.get("display_name", f"Unknown Trainee ({card_id})")
        equipped_supports = deck_by_team_slot.get(slot, [])
        support_count = len(equipped_supports)
        team_lines.append(
            f"**Slot {slot}:** {trainee_name}\n└ Deck: {support_count}/6 supports"
        )
    team_text = "\n".join(team_lines)
    grouped_transactions = await asyncio.to_thread(
        get_recent_grouped_transactions, target_user_id, limit=5
    )
    if grouped_transactions:
        transaction_lines = [
            format_grouped_economy_transaction(transaction).split("\n")[0]
            for transaction in grouped_transactions[:5]
        ]
        transaction_text = "\n".join(transaction_lines)
    else:
        transaction_text = "No economy activity yet."
    embed = discord.Embed(
        title=(f"🏇 {target_display_name}'s Game Profile"),
        description=(
            f"{CARAT_EMOJI} **Carats:** "
            f"{balance_amount:,}\n"
            f"{TRAINEES_EMOJI} **Trainees Owned:** "
            f"{len(trainee_rows):,}\n"
            f"{SUPPORT_CARDS_EMOJI} **Support Cards Owned:** "
            f"{owned_support_count:,}"
            + (
                f"\n📺 **Displayed Support Card:** {displayed_support_count}"
                if displayed_support_count
                else ""
            )
        ),
        color=discord.Color.gold(),
    )
    fishing_stats = await asyncio.to_thread(get_fishing_stats, target_user_id)
    embed.add_field(
        name="🎣 Fishing",
        value=(
            f"**Fishing Coins:** "
            f"{fishing_stats['fishing_coins']:,}\n"
            f"**Fish Caught:** "
            f"{fishing_stats['total_fish_caught']:,}\n"
            f"**Perfect Casts:** "
            f"{fishing_stats['perfect_casts']:,}"
        ),
        inline=False,
    )
    equipped_title = await asyncio.to_thread(get_equipped_title, target_user_id)
    embed.add_field(name="🏁 Equipped Team", value=team_text, inline=False)
    embed.add_field(
        name="🏆 Race Record",
        value=(
            f"**Races:** "
            f"{player['races_played']:,}\n"
            f"**Wins:** "
            f"{player['races_won']:,}\n"
            f"**Losses:** "
            f"{player['races_lost']:,}\n"
        ),
        inline=True,
    )
    embed.add_field(
        name="🏆 URA Tournament Record",
        value=(
            f"**Tournament Games:** {int(player.get('tournament_games', 0)):,}\n"
            f"**Wins:** {int(player.get('tournament_wins', 0)):,}\n"
            f"**Losses:** {int(player.get('tournament_losses', 0)):,}\n"
            f"**Championships:** {int(player.get('championships', 0)):,}"
        ),
        inline=True,
    )
    embed.add_field(
        name="📜 Recent Economy Activity", value=transaction_text[:1024], inline=False
    )
    embed.set_footer(text=(f"Account created: {player['created_at'][:10]}"))
    title_file = None
    title_path = title_image_path(equipped_title)
    if title_path is not None:
        title_file = discord.File(
            str(title_path),
            filename="equipped_title.png",
        )
        embed.set_thumbnail(url="attachment://equipped_title.png")
    send_kwargs = {"embed": embed}
    if title_file is not None:
        send_kwargs["file"] = title_file
    await ctx.send(**send_kwargs)


@bot.command()
async def pull(ctx, gacha_type=None, banner_number=None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if gacha_type is None:
        await ctx.send(
            "❌ Missing gacha type.\nUsage: `!pull <trainee/support> [banner number]`"
        )
        return
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        await ctx.send("❌ Choose either `trainee` or `support`.")
        return
    parsed_banner = None
    if banner_number is not None:
        try:
            parsed_banner = int(banner_number)
        except ValueError:
            await ctx.send("❌ Banner number must be a whole number.")
            return
        total_banners = get_banner_count(normalized_type)
        if parsed_banner < 1 or parsed_banner > total_banners:
            await ctx.send(
                f"❌ Available {normalized_type} banners: `1–{total_banners}`."
            )
            return
    try:
        session = PermanentGachaSession(
            owner_id=ctx.author.id,
            gacha_type=normalized_type,
            banner_number=parsed_banner,
        )
    except Exception as error:
        await ctx.send(f"❌ Could not open permanent gacha: {error}")
        return
    view = PermanentGachaView(session)
    message = await ctx.send(embed=build_permanent_gacha_embed(session), view=view)
    view.message = message


@bot.command()
async def economylog(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    transactions = await asyncio.to_thread(
        get_transaction_history, ctx.author.id, limit=None
    )
    grouped_transactions = await asyncio.to_thread(group_economy_transactions, transactions)
    if not grouped_transactions:
        await ctx.send("❌ You do not have any economy activity yet.")
        return
    balance = await asyncio.to_thread(get_balance, ctx.author.id)
    lines = [
        format_grouped_economy_transaction(transaction)
        for transaction in grouped_transactions
    ]
    entries_per_page = 10
    chunks = [
        lines[index : index + entries_per_page]
        for index in range(0, len(lines), entries_per_page)
    ]
    pages = []
    total_pages = len(chunks)
    for page_number, chunk in enumerate(chunks, start=1):
        embed = discord.Embed(
            title=(f"{CARAT_EMOJI} {ctx.author.display_name}'s Economy Log"),
            description="\n\n".join(chunk),
            color=discord.Color.gold(),
        )
        embed.add_field(
            name=f"{CARAT_EMOJI} Current Balance",
            value=(f"**{balance:,}**"),
            inline=False,
        )
        embed.set_footer(
            text=(
                f"Page {page_number}/{total_pages} • "
                f"{len(grouped_transactions)} activities"
            )
        )
        pages.append(embed)
    view = EconomyLogView(owner_id=ctx.author.id, pages=pages)
    await ctx.send(embed=pages[0], view=(view if len(pages) > 1 else None))


@bot.command()
async def selector(ctx, selector_type=None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if selector_type is None:
        await ctx.send("❌ Usage:\n`!selector trainee`\n`!selector support`")
        return
    try:
        config_data = get_selector_config(selector_type)
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    tickets = get_game_item_quantity(ctx.author.id, config_data["item_key"])
    if tickets <= 0:
        await ctx.send(
            f"❌ You do not own a "
            f"{config_data['emoji']} "
            f"**{config_data['ticket_name']}**."
        )
        return
    try:
        view = SelectorView(owner_id=ctx.author.id, selector_type=selector_type)
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    await ctx.send(embed=view.build_embed(), view=view)


@bot.command()
async def starunlock(ctx, *, trainee_name):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    card_id, display_name, card_data = find_trainee_by_name(trainee_name)
    if card_id is None:
        await ctx.send("❌ Trainee not found. Use the full trainee name.")
        return
    base_stars = int(card_data.get("rarity", 0))
    if base_stars not in {1, 2, 3}:
        await ctx.send("❌ That trainee has invalid base Star data.")
        return
    info = get_star_unlock_info(ctx.author.id, card_id, base_stars)
    if info["cost"] is None:
        status_text = "This trainee is already at the maximum 5★."
    elif info["can_unlock"] and info["owned"]:
        status_text = "You have enough Star Pieces to upgrade."
    elif info["can_unlock"]:
        status_text = "You have enough Star Pieces to unlock this trainee."
    elif info["owned"]:
        status_text = "You do not have enough Star Pieces to upgrade yet."
    else:
        status_text = "You do not have enough Star Pieces to unlock this trainee yet."
    embed = discord.Embed(
        title="⭐ Trainee Star Unlock",
        description=(f"## {display_name}\n{status_text}"),
        color=discord.Color.gold(),
    )
    embed.add_field(
        name="Current Stars",
        value=(
            f"**{info['current_stars']}⭐**"
            if info["owned"]
            else "**Not unlocked**"
        ),
        inline=True,
    )
    embed.add_field(
        name=("Upgrade Cost" if info["owned"] else "Unlock Cost"),
        value=(
            f"**{info['cost']:,} Star Pieces**"
            if info["cost"] is not None
            else "**Maximum**"
        ),
        inline=True,
    )
    embed.add_field(
        name="Available Star Pieces",
        value=(f"**{info['star_pieces']:,}**"),
        inline=True,
    )
    if info["can_unlock"]:
        view = TraineeStarUnlockView(
            owner_id=ctx.author.id,
            card_id=card_id,
            display_name=display_name,
            base_stars=base_stars,
            target_stars=info["target_stars"],
        )
    else:
        view = None
    await ctx.send(embed=embed, view=view)


@bot.command()
async def equiptrainee(ctx, slot=None, *, trainee_name=None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if slot is None or trainee_name is None:
        await ctx.send("❌ Usage: `!equiptrainee <slot> <trainee>`")
        return
    card_id, display_name = find_owned_trainee_by_name(ctx.author.id, trainee_name)
    if card_id is None:
        await ctx.send("❌ Owned trainee not found. Use the full inventory name.")
        return
    try:
        result = equip_trainee(
            user_id=ctx.author.id, slot_number=slot, trainee_card_id=card_id
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    embed = discord.Embed(
        title="✅ Trainee Equipped",
        description=(f"**{display_name}** was equipped in team slot **{int(slot)}**."),
        color=discord.Color.green(),
    )
    embed.add_field(
        name="Calculated Stats",
        value=(
            f"{SPEED_EMOJI} Speed: **{result['stats']['speed']:,}**\n"
            f"{STAMINA_EMOJI} Stamina: **{result['stats']['stamina']:,}**\n"
            f"{POWER_EMOJI} Power: **{result['stats']['power']:,}**\n"
            f"{GUTS_EMOJI} Guts: **{result['stats']['guts']:,}**\n"
            f"{WIT_EMOJI} Wit: **{result['stats']['wit']:,}**"
        ),
        inline=False,
    )
    embed.set_footer(text="The support deck and held item from this slot were transferred.")
    await ctx.send(embed=embed)


@bot.command()
async def unequiptrainee(ctx, slot=None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if slot is None:
        await ctx.send("❌ Usage: `!unequiptrainee <slot>`")
        return
    try:
        unequip_trainee(ctx.author.id, slot)
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    await ctx.send(f"✅ Team slot **{int(slot)}** was cleared.")


class PalAllocationModal(discord.ui.Modal):
    def __init__(
        self,
        owner_id,
        team_slot,
        deck_slot,
        support_id,
        support_name,
        rarity,
        limit_break,
        source_view,
    ):
        super().__init__(title="Allocate Pal Support Stats")
        self.owner_id = int(owner_id)
        self.team_slot = int(team_slot)
        self.deck_slot = int(deck_slot)
        self.support_id = int(support_id)
        self.support_name = str(support_name)
        self.rarity = int(rarity)
        self.limit_break = int(limit_break)
        self.source_view = source_view
        self.pool = get_pal_pool(
            self.limit_break,
            self.rarity,
            self.support_id,
        )
        self.speed_input = discord.ui.TextInput(
            label="Speed",
            placeholder="0",
            default="0",
            required=True,
            max_length=4,
        )
        self.stamina_input = discord.ui.TextInput(
            label="Stamina",
            placeholder="0",
            default="0",
            required=True,
            max_length=4,
        )
        self.power_input = discord.ui.TextInput(
            label="Power",
            placeholder="0",
            default="0",
            required=True,
            max_length=4,
        )
        self.guts_input = discord.ui.TextInput(
            label="Guts",
            placeholder="0",
            default="0",
            required=True,
            max_length=4,
        )
        self.wit_input = discord.ui.TextInput(
            label="Wit",
            placeholder=(f"All five values may total up to {self.pool:,}"),
            default=str(self.pool),
            required=True,
            max_length=4,
        )
        self.add_item(self.speed_input)
        self.add_item(self.stamina_input)
        self.add_item(self.power_input)
        self.add_item(self.guts_input)
        self.add_item(self.wit_input)

    async def on_submit(
        self,
        interaction,
    ):
        # A Pal allocation recalculates the entire trainee/deck.  Acknowledge
        # the modal first so Discord does not expire the interaction while that
        # work is in progress.
        await interaction.response.defer(ephemeral=True, thinking=True)
        if interaction.user.id != self.owner_id:
            await interaction.followup.send(
                "❌ This Pal allocation belongs to another trainer.",
                ephemeral=True,
            )
            return
        try:
            values = {
                "speed": int(str(self.speed_input.value).strip()),
                "stamina": int(str(self.stamina_input.value).strip()),
                "power": int(str(self.power_input.value).strip()),
                "guts": int(str(self.guts_input.value).strip()),
                "wit": int(str(self.wit_input.value).strip()),
            }
        except ValueError:
            await interaction.followup.send(
                "❌ Every allocation must be a whole number.",
                ephemeral=True,
            )
            return
        try:
            allocation, updated, effective_copies, allocated_copies = await asyncio.to_thread(
                save_pal_allocation_for_display,
                user_id=self.owner_id,
                team_slot=self.team_slot,
                deck_slot=self.deck_slot,
                support_id=self.support_id,
                allocation=values,
                rarity=self.rarity,
                limit_break=self.limit_break,
            )
        except ValueError as error:
            await interaction.followup.send(f"? {error}", ephemeral=True)
            return
        support_breakdown = get_equipped_support_breakdown(
            updated,
            self.deck_slot,
            self.support_id,
        )
        previous_stats = calculate_stats_without_support(
            updated,
            support_breakdown,
        )

        allocated_points = sum(allocation.values())
        embed = discord.Embed(
            title="✅ Pal Support Equipped",
            description=(
                f"**{self.support_name}** "
                f"({format_limit_break(self.limit_break)})\n"
                f"Equipped to team slot **{self.team_slot}**, "
                f"deck slot **{self.deck_slot}**."
            ),
            color=discord.Color.green(),
        )
        embed.add_field(
            name="Copy Allocation",
            value=format_copy_allocation(
                allocated_copies,
                effective_copies,
            ),
            inline=True,
        )
        embed.add_field(
            name="Previous Stats (stats without this card)",
            value=format_stat_block(previous_stats),
            inline=True,
        )
        embed.add_field(
            name=(
                f"Updated Stats — "
                f"{allocated_points:,}/{self.pool:,} Pal Points"
            ),
            value=format_stat_block(
                updated["stats"],
                allocation,
            ),
            inline=False,
        )
        if self.source_view.message is not None:
            await self.source_view.message.edit(
                embed=embed,
                view=None,
            )
        self.source_view.stop()
        await interaction.followup.send(
            "✅ Pal stat allocation saved.",
            ephemeral=True,
        )


class PalAllocationView(discord.ui.View):
    def __init__(
        self,
        owner_id,
        team_slot,
        deck_slot,
        support_id,
        support_name,
        rarity,
        limit_break,
    ):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.team_slot = int(team_slot)
        self.deck_slot = int(deck_slot)
        self.support_id = int(support_id)
        self.support_name = str(support_name)
        self.rarity = int(rarity)
        self.limit_break = int(limit_break)
        self.message = None

    async def interaction_check(
        self,
        interaction,
    ):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This Pal allocation belongs to another trainer.",
            ephemeral=True,
        )
        return False

    @discord.ui.button(
        label="Allocate Pal Stats",
        emoji="📊",
        style=discord.ButtonStyle.primary,
    )
    async def allocate_button(
        self,
        interaction,
        button,
    ):
        self.message = interaction.message
        await interaction.response.send_modal(
            PalAllocationModal(
                owner_id=self.owner_id,
                team_slot=self.team_slot,
                deck_slot=self.deck_slot,
                support_id=self.support_id,
                support_name=self.support_name,
                rarity=self.rarity,
                limit_break=self.limit_break,
                source_view=self,
            )
        )


@bot.command()
async def equipsupport(ctx, uma_slot=None, deck_slot=None, *, command_text=None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if uma_slot is None or deck_slot is None or not command_text:
        await ctx.send(
            "❌ Usage:\n"
            "`!equipsupport <trainee-slot> "
            "<deck-slot> <support> <LB>`\n"
            "Example:\n"
            "`!equipsupport 1 2 "
            "Yukino Bijin (SSR Wit) 4`"
        )
        return
    support_parts = command_text.rsplit(" ", 1)
    if len(support_parts) != 2:
        await ctx.send("❌ You must include a limit break between 0 and 4.")
        return
    support_name = support_parts[0].strip()
    lb_text = support_parts[1].strip().lower()
    if lb_text in {"mlb", "4lb"}:
        limit_break = 4
    else:
        lb_text = lb_text.replace("lb", "")
        try:
            limit_break = int(lb_text)
        except ValueError:
            await ctx.send("❌ Limit break must be `0`, `1`, `2`, `3`, `4`, or `MLB`.")
            return
    support_id, display_name, card_data = find_owned_support_by_name(
        ctx.author.id, support_name
    )
    if support_id is None:
        await ctx.send("❌ Owned support card not found. Use the full inventory name.")
        return
    try:
        result = equip_support(
            user_id=ctx.author.id,
            team_slot=uma_slot,
            deck_slot=deck_slot,
            support_id=support_id,
            limit_break=limit_break,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    from Game.stats import normalize_support_type

    support_type = normalize_support_type(card_data)

    effective_copies = get_effective_support_copies(
        ctx.author.id,
        support_id,
    )
    allocated_copies = get_allocated_support_copies(
        ctx.author.id,
        support_id,
    )

    if support_type == "pal":
        pool = get_pal_pool(
            limit_break,
            int(card_data.get("rarity", 3)),
            support_id,
        )
        view = PalAllocationView(
            owner_id=ctx.author.id,
            team_slot=int(uma_slot),
            deck_slot=int(deck_slot),
            support_id=support_id,
            support_name=display_name,
            rarity=int(card_data.get("rarity", 3)),
            limit_break=limit_break,
        )
        embed = discord.Embed(
            title="📊 Allocate Pal Support Stats",
            description=(
                f"**{display_name}** "
                f"({format_limit_break(limit_break)}) was equipped to "
                f"team slot **{int(uma_slot)}**, "
                f"deck slot **{int(deck_slot)}**.\n\n"
                f"This Pal card has **{pool:,} stat points** to allocate. "
                "Press the button below and distribute any amount up to "
                "that maximum across Speed, Stamina, Power, Guts, and Wit. "
                "Your trainee's growth rates apply to these points."
            ),
            color=discord.Color.gold(),
        )
        embed.add_field(
            name="Copy Allocation",
            value=format_copy_allocation(
                allocated_copies,
                effective_copies,
            ),
            inline=True,
        )
        embed.add_field(
            name="Current Stats",
            value=format_pal_current_stats(result),
            inline=False,
        )

        message = await ctx.send(
            embed=embed,
            view=view,
        )
        view.message = message
        return

    support_breakdown = get_equipped_support_breakdown(
        result,
        deck_slot,
        support_id,
    )
    added_stats = (
        support_breakdown.get("effect", {})
        if support_breakdown
        else {}
    )

    embed = discord.Embed(
        title="✅ Support Equipped",
        description=(
            f"**{display_name}** "
            f"({format_limit_break(limit_break)})\n"
            f"Equipped to **{result['display_name']}**, "
            f"deck slot **{int(deck_slot)}**."
        ),
        color=discord.Color.green(),
    )
    embed.add_field(
        name="Copy Allocation",
        value=format_copy_allocation(
            allocated_copies,
            effective_copies,
        ),
        inline=True,
    )
    embed.add_field(
        name="Updated Stats",
        value=format_stat_block(
            result["stats"],
            added_stats,
        ),
        inline=True,
    )

    await ctx.send(embed=embed)


@bot.command()
async def unequipsupport(ctx, uma_slot=None, deck_slot=None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if uma_slot is None or deck_slot is None:
        await ctx.send("❌ Usage: `!unequipsupport <trainee-slot> <deck-slot>`")
        return
    try:
        unequip_support(user_id=ctx.author.id, team_slot=uma_slot, deck_slot=deck_slot)
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    await ctx.send(
        f"✅ Support removed from Uma slot "
        f"**{int(uma_slot)}**, deck slot "
        f"**{int(deck_slot)}**."
    )


@bot.command(name="equipitem")
async def equip_item_command(ctx):
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    items = get_owned_held_items(ctx.author.id)
    if not items:
        await ctx.send("❌ You do not own any unequipped held items.")
        return
    embed = discord.Embed(
        title="🎒 Equip Held Item",
        description=(
            "Choose an item to equip "
            "to one of your Umamusume.\n\n"
                "Each Umamusume can hold up to "
                "**two items at a time**."
        ),
        color=discord.Color.gold(),
    )
    await ctx.send(embed=embed, view=EquipItemView(ctx.author.id))


@bot.command(name="unequipitem")
async def unequip_item_command(ctx):
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    embed = discord.Embed(
        title="🎒 Unequip Held Item",
        description=(
            "Choose an Umamusume to "
            "remove their held item.\n\n"
            "The item will return to "
            "your inventory."
        ),
        color=discord.Color.gold(),
    )
    team = get_game_team(ctx.author.id)
    has_equipped_team_item = any(
        slot.get("trainee_card_id") is not None
        and get_held_items(ctx.author.id, int(slot["trainee_card_id"]))
        for slot in team
    )
    if not has_equipped_team_item:
        await ctx.send(
            "❌ None of your current team Umamusume have a held item equipped."
        )
        return
    await ctx.send(embed=embed, view=UnequipItemView(ctx.author.id))


@bot.command()
async def team(ctx, uma_slot=None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    #
    # SINGLE TRAINEE
    #
    if uma_slot is not None:
        try:
            result = calculate_uma_stats(ctx.author.id, uma_slot)
        except ValueError as error:
            await ctx.send(f"❌ {error}")
            return
        if result is None:
            await ctx.send("❌ That team slot is empty.")
            return
        stats_data = result["stats"]
        aptitudes = result.get("aptitudes", {})
        embed = discord.Embed(
            title=(f"📊 {result['display_name']} — {result['current_stars']}⭐"),
            color=discord.Color.gold(),
        )
        embed.add_field(
            name="Stats",
            value=(
                f"{SPEED_EMOJI} Speed: "
                f"**{stats_data['speed']:,}**\n"
                f"{STAMINA_EMOJI} Stamina: "
                f"**{stats_data['stamina']:,}**\n"
                f"{POWER_EMOJI} Power: "
                f"**{stats_data['power']:,}**\n"
                f"{GUTS_EMOJI} Guts: "
                f"**{stats_data['guts']:,}**\n"
                f"{WIT_EMOJI} Wit: "
                f"**{stats_data['wit']:,}**"
            ),
            inline=True,
        )
        aptitude_lines = [
            f"{TURF_EMOJI} Turf: **{aptitudes.get('turf', 'G')}**",
            f"{DIRT_EMOJI} Dirt: **{aptitudes.get('dirt', 'G')}**",
            f"{SPRINT_EMOJI} Sprint: **{aptitudes.get('sprint', 'G')}**",
            f"{MILE_EMOJI} Mile: **{aptitudes.get('mile', 'G')}**",
            f"{MEDIUM_EMOJI} Medium: **{aptitudes.get('medium', 'G')}**",
            f"{LONG_EMOJI} Long: **{aptitudes.get('long', 'G')}**",
        ]
        embed.add_field(name="Aptitudes", value="\n".join(aptitude_lines), inline=True)
        growth_emojis = {
            "speed": SPEED_EMOJI,
            "stamina": STAMINA_EMOJI,
            "power": POWER_EMOJI,
            "guts": GUTS_EMOJI,
            "wit": WIT_EMOJI,
        }
        growth_lines = []
        for stat_name, bonus in result["stat_bonuses"].items():
            if bonus <= 0:
                continue
            growth_lines.append(
                f"{growth_emojis.get(stat_name, '')} "
                f"{stat_name.title()}: "
                f"**+{bonus:g}%**"
            )
        embed.add_field(
            name="Growth Rates",
            value=("\n".join(growth_lines) if growth_lines else "None"),
            inline=False,
        )
        held_items = get_held_items(ctx.author.id, result["trainee_card_id"])
        held_item_lines = []
        for held_item in held_items:
            held_definition = HELD_ITEM_DEFINITIONS.get(held_item["item_key"], {})
            held_item_text = " ".join(
                str(
                    held_definition.get(
                        "name", format_item_name(held_item["item_key"])
                    )
                ).split()
            )
            item_data = " ".join(
                str(held_item.get("item_data") or "").split()
            )
            if held_definition.get("type") == "aptitude_boost" and item_data:
                held_item_text += f" — {item_data.replace('_', ' ').title()} +1"
            held_item_lines.append(
                f"**{int(held_item['slot_number'])}. {held_item_text}**"
            )
        embed.add_field(
            name="🎒 Held Items",
            value=("\n".join(held_item_lines) or "None"),
            inline=False,
        )
        support_lines = []
        for support in result["supports"]:
            support_lines.append(
                f"**{support['deck_slot']}.** "
                f"{support['display_name']} "
                f"— "
                f"{format_limit_break(support['limit_break'])}"
            )
        embed.add_field(
            name=f"{SUPPORT_CARDS_EMOJI} Support Deck",
            value=(
                "\n".join(support_lines) if support_lines else "No supports equipped."
            )[:1024],
            inline=False,
        )
        embed.set_footer(text="Build stats are capped at 1,200.")
        await ctx.send(embed=embed)
        return
    #
    # FULL TEAM
    #
    results = []
    for slot_number in range(1, 4):
        result = calculate_uma_stats(ctx.author.id, slot_number)
        if result is not None:
            results.append(result)
    if not results:
        await ctx.send("❌ You do not have any equipped trainees.")
        return
    embed = discord.Embed(
        title=(f"📊 {ctx.author.display_name}'s Team Stats"), color=discord.Color.gold()
    )
    for result in results:
        stats_data = result["stats"]
        embed.add_field(
            name=(
                f"Slot {result['team_slot']} — "
                f"{result['display_name']} "
                f"{result['current_stars']}⭐"
            ),
            value=(
                f"{SPEED_EMOJI} Speed: "
                f"**{stats_data['speed']:,}**\n"
                f"{STAMINA_EMOJI} Stamina: "
                f"**{stats_data['stamina']:,}**\n"
                f"{POWER_EMOJI} Power: "
                f"**{stats_data['power']:,}**\n"
                f"{GUTS_EMOJI} Guts: "
                f"**{stats_data['guts']:,}**\n"
                f"{WIT_EMOJI} Wit: "
                f"**{stats_data['wit']:,}**\n"
                f"{SUPPORT_CARDS_EMOJI} Deck: "
                f"**{len(result['supports'])}/6**\n\n"
            ),
            inline=False,
        )
        embed.set_footer(
            text=(
                "Use !team <trainee-slot> to view "
                "that trainee's full stats, aptitudes, "
                "growth rates, and support deck."
            )
        )
    await ctx.send(embed=embed)


@bot.command()
async def supportinfo(ctx, *, support_name):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    support_id, display_name, card_data = find_owned_support_by_name(
        ctx.author.id, support_name
    )
    if support_id is None:
        await ctx.send(
            "❌ Owned support card not found. Use its complete inventory name."
        )
        return
    rarity = int(card_data.get("rarity", 0))
    info = get_support_upgrade_info(ctx.author.id, support_id, rarity)
    rarity_name = {1: "R", 2: "SR", 3: "SSR"}.get(rarity, "Unknown")
    rarity_emoji = {1: R_EMOJI, 2: SR_EMOJI, 3: SSR_EMOJI}.get(
        rarity, SUPPORT_CARDS_EMOJI
    )
    embed = discord.Embed(
        title=(f"{SUPPORT_CARDS_EMOJI} Support Card Information"),
        description=f"## {display_name}",
        color=discord.Color.blue(),
    )
    embed.add_field(
        name="Rarity", value=(f"{rarity_emoji} **{rarity_name}**"), inline=True
    )
    embed.add_field(
        name="Owned Copies", value=(f"**{info['copies_owned']:,}**"), inline=True
    )
    if rarity == 3:
        crystal_emoji = RAINBOW_UNCAP_CRYSTAL_EMOJI
    elif rarity == 2:
        crystal_emoji = GOLD_UNCAP_CRYSTAL_EMOJI
    else:
        crystal_emoji = SUPPORT_CARDS_EMOJI
    embed.add_field(
        name=(f"{crystal_emoji} Crystal Uncaps"),
        value=(f"**{info['crystal_uncaps_used']:,}**"),
        inline=True,
    )
    embed.add_field(
        name="Effective Copies",
        value=(f"**{info['effective_copies']:,}**"),
        inline=True,
    )
    embed.add_field(
        name="Maximum Single Instance",
        value=(
            "**MLB / 4LB**"
            if (info["maximum_single_instance_lb"] == 4)
            else (f"**{info['maximum_single_instance_lb']}LB**")
        ),
        inline=True,
    )
    if info["is_crystal_eligible"]:
        embed.add_field(
            name=(f"{crystal_emoji} Available Crystals"),
            value=(f"**{info['crystals_available']:,}**"),
            inline=True,
        )
    embed.set_footer(
        text=(
            "Effective copies determine how many "
            "instances and limit breaks can be allocated."
        )
    )
    await ctx.send(embed=embed)


@bot.command()
async def uncap(ctx, *, command_text):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    parts = command_text.rsplit(" ", 1)
    amount = 1
    support_name = command_text
    if len(parts) == 2:
        try:
            parsed_amount = int(parts[1])
        except ValueError:
            parsed_amount = None
        if parsed_amount is not None:
            support_name = parts[0]
            amount = parsed_amount
    if amount <= 0:
        await ctx.send("❌ Crystal amount must be positive.")
        return
    support_id, display_name, card_data = find_owned_support_by_name(
        ctx.author.id, support_name
    )
    if support_id is None:
        await ctx.send("❌ Owned support card not found.")
        return
    rarity = int(card_data.get("rarity", 0))
    info = get_support_upgrade_info(ctx.author.id, support_id, rarity)
    if not info["is_crystal_eligible"]:
        await ctx.send("❌ This card cannot use SR or SSR uncap crystals.")
        return
    if info["crystals_available"] < amount:
        await ctx.send(
            f"❌ You need **{amount:,}** crystals, "
            f"but only have "
            f"**{info['crystals_available']:,}**."
        )
        return
    rarity_name = "SSR" if rarity == 3 else "SR"
    crystal_emoji = (
        RAINBOW_UNCAP_CRYSTAL_EMOJI if rarity == 3 else GOLD_UNCAP_CRYSTAL_EMOJI
    )
    embed = discord.Embed(
        title=(f"{crystal_emoji} Confirm Support Uncap"),
        description=(
            f"## {display_name}\n"
            f"Use {crystal_emoji} "
            f"**{amount:,} {rarity_name} "
            "uncap crystal" + ("" if amount == 1 else "s") + "**?"
        ),
        color=discord.Color.gold(),
    )
    embed.add_field(
        name="Current Effective Copies",
        value=(f"**{info['effective_copies']:,}**"),
        inline=True,
    )
    embed.add_field(
        name="After Uncap",
        value=(f"**{info['effective_copies'] + amount:,} effective copies**"),
        inline=True,
    )
    embed.add_field(
        name="Crystals Remaining After",
        value=(f"**{info['crystals_available'] - amount:,}**"),
        inline=True,
    )
    view = SupportUncapView(
        owner_id=ctx.author.id,
        support_id=support_id,
        rarity=rarity,
        amount=amount,
        display_name=display_name,
    )
    await ctx.send(embed=embed, view=view)


@bot.command()
async def scenarioack(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    notice = await asyncio.to_thread(pending_notice,ctx.author.id)
    if notice is None:
        await ctx.send("You have no pending scenario-link notices.")
        return
    # Keep private loadout details in DMs; the fallback channel button only
    # states the change and is bound to the requesting trainer.
    await ctx.send(
        f"{ctx.author.mention}, your scenario-link bonuses changed. Affected Pal/Group "
        "cards were unequipped and ordinary cards were retained. Review your team, then "
        "acknowledge the notice to enter new races.",
        view=ScenarioNoticeView(notice["notice_id"],ctx.author.id),
    )


@bot.command()
async def challenge(ctx, opponent: discord.Member = None, wager: int = 0):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if opponent is None:
        await ctx.send("❌ Usage: `!challenge @user <wager>`")
        return
    if opponent.bot:
        await ctx.send("❌ You cannot challenge a bot.")
        return
    opponent_viewer_id = get_linked_viewer_id(opponent.id)
    if opponent_viewer_id is None:
        await ctx.send(
            "❌ That user does not have a game account linked to a club identity."
        )
        return
    context = context_for_command(ctx)
    if active_membership_for_viewer(context.club_id, opponent_viewer_id) is None:
        await ctx.send("❌ That trainer is not an active member of this club.")
        return
    try:
        create_challenge(
            challenger_id=ctx.author.id,
            opponent_id=opponent.id,
            wager=wager,
            club_id=context.club_id,
            guild_id=context.guild_id,
            installation_id=context.installation_id,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    embed = discord.Embed(
        title="⚔️ Race Challenge",
        description=(
            f"{ctx.author.mention} challenged "
            f"{opponent.mention}!\n\n"
            f"{CARAT_EMOJI} "
            f"**Wager:** {wager:,} Carats each\n"
            f"{CARAT_EMOJI} "
            f"**Total pot:** "
            f"{wager * 2:,} Carats\n\n"
            f"{opponent.mention} may use "
            "`!accept` or `!decline`."
        ),
        color=discord.Color.gold(),
    )
    embed.set_footer(text="Challenge expires in 10 minutes.")
    await ctx.send(embed=embed)


@bot.group(name="season", invoke_without_command=True)
async def season_command(ctx, opponent: discord.Member = None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if not ura_league_is_enabled(ctx):
        await ctx.send(
            "❌ URA League is disabled in this server. Configure a valid "
            "`ura_league_channel_id` to opt in. Existing season progress is "
            "kept while the channel is unavailable."
        )
        return
    if opponent is None:
        context = context_for_command(ctx)
        embed = discord.Embed(
            title=f"🏆 URA League — {ura_month_key()}",
            description=ura_dashboard_for_user(
                ctx.author.id,
                club_id=context.club_id,
            ),
            color=discord.Color.gold(),
        )
        embed.add_field(
            name="Commands",
            value=(
                "`!season @player` — challenge an eligible trainer\n"
                "`!season standings` — view the complete standings"
            ),
            inline=False,
        )
        await ctx.send(embed=embed)
        return
    if opponent.bot:
        await ctx.send("❌ You cannot challenge a bot.")
        return
    opponent_viewer_id = get_linked_viewer_id(opponent.id)
    if opponent_viewer_id is None:
        await ctx.send("❌ That user does not have a linked game account.")
        return
    context = context_for_command(ctx)
    if active_membership_for_viewer(context.club_id, opponent_viewer_id) is None:
        await ctx.send("❌ That trainer is not an active member of this club.")
        return
    try:
        challenge = create_league_challenge(
            ctx.author.id,
            opponent.id,
            channel_enabled=True,
            club_id=context.club_id,
            guild_id=context.guild_id,
            installation_id=context.installation_id,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    if challenge["challenge_type"] == "season":
        contest = "Regular Season Game"
        detail = (
            f"**{ctx.author.display_name}:** "
            f"{challenge['challenger_game_number']} of 21\n"
            f"**{opponent.display_name}:** "
            f"{challenge['opponent_game_number']} of 21"
        )
    elif challenge["challenge_type"] == "season_tiebreak":
        contest = "Day 22 Tiebreak"
        detail = "This race is free and does not count toward the 21-game limit."
    else:
        contest = "Tournament Series"
        detail = f"**Series Game:** {challenge['challenger_game_number']}"
    embed = discord.Embed(
        title=f"🏆 URA League — {contest}",
        description=(
            f"{ctx.author.mention} challenged {opponent.mention}.\n\n"
            f"{detail}\n\n"
            f"{CARAT_EMOJI} **Wager:** {challenge['wager']:,} Carats each\n"
            f"{opponent.mention} may use `!accept` or `!decline`."
        ),
        color=discord.Color.gold(),
    )
    embed.set_footer(text="Challenge expires in 10 minutes.")
    await ctx.send(embed=embed)


@season_command.command(name="standings")
async def season_standings_command(ctx):
    if not is_bot_channel(ctx):
        return
    if not ura_league_is_enabled(ctx):
        await ctx.send("❌ URA League is disabled in this server.")
        return
    embed = discord.Embed(
        title=f"📊 {ura_month_key()} URA League Standings",
        description=format_ura_standings(
            club_id=context_for_command(ctx).club_id,
        ),
        color=discord.Color.blue(),
    )
    embed.set_footer(text=f"Current phase: {ura_phase_label()}")
    await ctx.send(embed=embed)


@bot.command()
async def practice(ctx, opponent: discord.Member = None):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if opponent is None:
        await ctx.send("❌ Usage: `!practice @user`")
        return
    if opponent.bot:
        await ctx.send("❌ You cannot practice against a bot.")
        return
    if opponent.id == ctx.author.id:
        await ctx.send("❌ You cannot practice against yourself.")
        return
    opponent_viewer_id = get_linked_viewer_id(opponent.id)
    if opponent_viewer_id is None:
        await ctx.send(
            "❌ That user does not have a game account linked to a club identity."
        )
        return
    context = context_for_command(ctx)
    if active_membership_for_viewer(context.club_id, opponent_viewer_id) is None:
        await ctx.send("❌ That trainer is not an active member of this club.")
        return
    view = PracticeSetupView(
        owner=ctx.author,
        opponent=opponent,
        context=context,
    )
    await ctx.send(embed=view.build_embed(), view=view)


async def _accept_starting_race(*args, **kwargs):
    """Do DB and engine preparation off-loop; refund an abandoned committed start."""
    task = asyncio.create_task(asyncio.to_thread(accept_challenge, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            race_info, _ = await task
        except ValueError:
            pass
        else:
            await asyncio.to_thread(cancel_active_race, race_info["race_id"])
        raise


@bot.command()
async def accept(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    context = context_for_command(ctx)
    pending = await asyncio.to_thread(
        get_pending_challenge_for_user, ctx.author.id,
        club_id=context.club_id, guild_id=context.guild_id,
        installation_id=context.installation_id,
    )
    if pending is None or int(pending["opponent_id"]) != ctx.author.id:
        await ctx.send("You do not have a pending challenge to accept.")
        return
    if str(pending["challenge_type"] or "") in {
        "season", "season_tiebreak", "tournament",
    } and not ura_league_is_enabled(ctx):
        await ctx.send(
            "URA League is currently suspended because its configured "
            "channel is unavailable. No League race can begin."
        )
        return
    challenger_id = int(pending["challenger_id"])
    if ctx.guild.get_member(challenger_id) is None:
        await ctx.send("Both trainers must still be in the server.")
        return
    try:
        viewers = await asyncio.to_thread(
            linked_race_viewers, context.club_id, (challenger_id, ctx.author.id)
        )
        race_info, race_state = await _accept_starting_race(
            ctx.author.id, club_id=context.club_id, guild_id=context.guild_id,
            installation_id=context.installation_id,
            expected_challenge_id=int(pending["challenge_id"]), expected_viewers=viewers,
        )
    except ValueError as error:
        await ctx.send(str(error))
        return
    session = None
    started = False
    try:
        try:
            confirmed = await asyncio.to_thread(
                linked_race_viewers, context.club_id,
                (race_info["player_one_id"], race_info["player_two_id"]),
            )
            if confirmed != viewers:
                raise ValueError("A trainer's linked identity changed. Escrow will be refunded.")
        except ValueError as error:
            await ctx.send(str(error))
            return
        challenger = ctx.guild.get_member(race_info["player_one_id"])
        opponent = ctx.guild.get_member(race_info["player_two_id"])
        if challenger is None or opponent is None:
            await ctx.send("Both trainers must still be in the server. Escrow will be refunded.")
            return
        session = DiscordRaceSession(
            bot=bot, race_id=race_info["race_id"], state=race_state,
            player_one=challenger, player_two=opponent, wager=race_info["wager"],
            public_channel=ctx.channel, race_info=race_info,
        )
        for recipient_id, scouting_text in (race_info.get("scouting_reports") or {}).items():
            recipient = ctx.guild.get_member(int(recipient_id))
            if recipient is None:
                continue
            try:
                await recipient.send(embed=discord.Embed(
                    title="Tournament Scouting Report", description=scouting_text,
                    color=discord.Color.blue(),
                ))
            except discord.HTTPException:
                await ctx.send(
                    f"{recipient.mention}, I could not DM your opponent's "
                    "locked loadout. Enable DMs and ask an officer before continuing."
                )
        await ctx.send(f"Challenge accepted. Race #{race_info['race_id']} is starting!")
        await session.start()
        started = True
    finally:
        if not started:
            if session is not None:
                await session.abort_race()
            else:
                await asyncio.to_thread(cancel_active_race, race_info["race_id"])


@bot.command()
async def decline(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    try:
        context = context_for_command(ctx)
        decline_challenge(
            ctx.author.id,
            club_id=context.club_id,
            guild_id=context.guild_id,
            installation_id=context.installation_id,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    await ctx.send("✅ Challenge declined.")


@bot.command()
async def cancelchallenge(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    try:
        context = context_for_command(ctx)
        cancel_challenge(
            ctx.author.id,
            club_id=context.club_id,
            guild_id=context.guild_id,
            installation_id=context.installation_id,
        )
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    await ctx.send("✅ Your pending challenge was cancelled.")


@bot.command()
async def legend(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if get_active_race_row(ctx.author.id):
        await ctx.send(
            "❌ Finish your current normal or practice race before starting a Daily Legend Race."
        )
        return
    if ctx.author.id in ACTIVE_DAILY_LEGEND_RACES:
        session = ACTIVE_DAILY_LEGEND_RACES[ctx.author.id]

        if session.resolving:
            await ctx.send(
                "⏳ Your current Daily Legend turn is still resolving. "
                "Please wait a moment and use `!legend` again."
            )
            return

        # Stop the previous panel so only the newest panel accepts actions.
        session.view.stop()
        session.view = DailyLegendRaceView(session)

        await ctx.send(
            embed=session.build_embed(),
            view=session.view,
        )
        return
    try:
        embed = build_legend_overview_embed(ctx.author.id)
        view = DailyLegendSelectView(ctx.author.id)
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    if not view.has_eligible_trainee:
        await ctx.send(
            "❌ Equip an eligible trainee with all six support cards "
            "before entering a Daily Legend Race."
        )
        return
    await ctx.send(
        embed=embed,
        view=view,
    )


@bot.command()
async def outing(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    await ctx.send(
        embed=build_outing_hub_embed(ctx.author),
        view=OutingView(ctx.author.id),
    )


@bot.command(name="raid")
async def raid_command(ctx):
    if not is_bot_channel(ctx):
        return
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    try:
        lobby = create_lobby(ctx.author)
    except ValueError as error:
        await ctx.send(f"❌ {error}")
        return
    boss_art = raid_boss_image_path(lobby.boss)
    file = (
        discord.File(str(boss_art), filename="raid_boss.png")
        if boss_art is not None
        else None
    )
    send_kwargs = {
        "embed": lobby_embed(lobby),
        "view": RaidLobbyView(lobby),
    }
    if file is not None:
        send_kwargs["file"] = file
    message = await ctx.send(**send_kwargs)
    lobby.message = message


@bot.command(name="titles")
async def titles_command(ctx):
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    rows = get_titles(ctx.author.id)
    if not rows:
        return await ctx.send("You do not own any titles yet.")
    eq = get_equipped_title(ctx.author.id)
    lines = [
        ("⭐ " if eq and eq["title_key"] == r["title_key"] else "• ")
        + f"**{r['display_name']}** — "
        + format_title_unlock_date(r["unlocked_at"])
        + (f"\n> {r['unlock_requirement']}" if r.get("unlock_requirement") else "")
        for r in rows
    ]
    await ctx.send(
        embed=discord.Embed(
            title="🏷️ Your Titles",
            description="\n".join(lines),
            color=discord.Color.gold(),
        )
    )


@bot.command(name="equiptitle")
async def equip_title_command(ctx, *, title_name=None):
    player = await require_linked_game_player(ctx)
    if player is None:
        return
    if not title_name:
        return await ctx.send("❌ Usage: `!equiptitle <title name>`")
    try:
        r = equip_title(ctx.author.id, title_name)
    except ValueError as e:
        return await ctx.send(f"❌ {e}")
    await ctx.send(f"✅ Equipped **{r['display_name']}**.")


if not TOKEN:
    raise RuntimeError(
        "DISCORD_BOT_TOKEN is not set. Supply the bot token through that "
        "environment variable; do not place it in bot.py."
    )

try:
    ensure_gacha_data()
except Exception as error:
    raise RuntimeError(
        "GameTora gacha data could not be prepared. Check the network "
        "connection and try starting the bot again."
    ) from error

if automatic_scenario_links_enabled():
    ensure_scenario_catalogue()

schema_version = initialize_database()
runtime_health.mark_database_ready(schema_version)

initialize_extended_feature_tables()

initialize_ura_league_tables()

initialize_reward_tables()

initialize_outing_tables()

initialize_legend_tables()

initialize_held_item_tables()

initialize_attempt_reservation_table()

initialize_member_status_tracking()

restored_attempts = restore_interrupted_attempts()
if restored_attempts:
    print(
        f"[RACE RECOVERY] Restored "
        f"{restored_attempts} interrupted Legend/Raid attempt(s)."
    )

# Initialize the active automatic link snapshot before Discord can accept
# commands. Maintenance mode defers deck reconciliation to the watcher.
if not maintenance_is_enabled():
    try:
        report_scenario_link_result(sync_scenario_link_changes(), startup=True)
    except Exception as error:
        print(f"[SCENARIO LINKS] Startup reconciliation failed: {type(error).__name__}: {error}")

install_club_interaction_checks(discord.ui.View)
install_maintenance_interaction_checks(discord.ui.View)
install_club_interaction_checks(discord.ui.Modal)
install_maintenance_interaction_checks(discord.ui.Modal)

try:
    bot.run(TOKEN)
finally:
    runtime_health.mark_shutting_down()
    log_event(OPERATIONS_LOGGER, "process_stopped")
