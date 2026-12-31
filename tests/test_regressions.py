import asyncio
import ast
import json
import random
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gacha import gacha_import
from scripts.maintenance.fix_negative_balances import repair_negative_balances
from gacha.gacha_banners import get_banner
from gacha.gacha_engine import (
    build_weighted_pool,
    calculate_rarity_rates,
    get_pickup_ids,
)
from Game import database
from Game.accounts import create_player, get_player
from Game import scenario_links
from Game.attempt_reservations import (
    refund_attempt_session,
    reserve_attempts,
    restore_interrupted_attempts,
)
from Game.card_filters import (
    filter_trainee_inventory,
    normalize_support_category_filter,
    parse_inventory_filters,
    support_matches_category,
    trainee_inventory_sort_key,
)
from Game.challenges import cancel_active_race
from Game.club_state import (
    load_historical_months,
    load_monthly_reports,
    snapshot_is_finalized,
    upsert_snapshot,
)
from Game.economy import InsufficientCaratsError, add_carats, spend_carats
from Game.game_config import (
    LEGEND_MATCHUP_FIRST_CLEAR_CARATS,
    MONTHLY_CLUB_RANK_REWARDS,
    MONTHLY_PODIUM_REWARDS,
    PUSH_CLEAR_MARGIN_RATIO,
    PUSH_DOMINANT_MARGIN_RATIO,
    PUSH_MARGIN_INTENSITY_ALPHA,
    PUSH_MARGIN_INTENSITY_BETA,
    PUSH_MARGIN_INTENSITY_SCALE,
    PUSH_MARGIN_STAT_INFLUENCE_EXPONENT,
    PUSH_OVERWHELMING_MARGIN_RATIO,
    SPEED_ROLL_MAXIMUM_MULTIPLIER,
    SPEED_ROLL_MINIMUM_MULTIPLIER,
)
from Game.held_items import (
    A_PERFECT_VICTORY_ITEM_KEY,
    HELD_ITEM_DEFINITIONS,
    THE_REST_NOWHERE_ITEM_KEY,
    TREMENDOUS_MACHINE_ITEM_KEY,
    equip_held_item,
    get_held_items,
    initialize_held_item_tables,
    selectable_aptitude_boosts,
    unequip_held_item,
)
from Game.legend_races import (
    build_daily_legend_state,
    initialize_legend_tables,
    player_legend_unique_skill_available,
    record_legend_victory,
)
from Game.maintenance import maintenance_is_enabled, set_maintenance_mode
from Game.monthly_economy import get_club_tier, process_monthly_report_economy
from Game.outing import format_fishing_board
from Game.pal_allocations import set_pal_allocation
from Game.race_dialogue import (
    LEGEND_ENCOUNTERS,
    LEGEND_LINES,
    legend_encounter,
    raid_encounter,
    raid_result_dialogue,
)
from Game.race_result_dialogue import (
    LEGEND_ENCOUNTER_RESULT_LINES,
    LEGEND_RESULT_LINES,
    legend_result_dialogue,
)
from Game.race_engine import (
    RaceAction,
    RaceConditions,
    RaceState,
    RaceUma,
    _progressive_power_distance,
    _obey_tier_for_race,
    _update_rest_nowhere_marks,
    activate_obey_passives,
    activate_duel_passive,
    get_duel_window,
    get_temporary_speed,
    get_travel_stamina_cost_per_meter,
    generate_race_conditions,
    is_duel_eligible,
    perform_recover,
    perform_run,
    resolve_turn,
    roll_action_success,
    roll_push_margin,
    spend_stamina,
    restore_duel_passives,
)
from Game.race_results import (
    _margin_text,
    complete_race_results,
    format_race_results,
    format_race_results_header,
)
from Game.racetracks import RACETRACK_SURFACES
from Game.real_gacha import PermanentGachaSession
from Game.raid_bosses import (
    _add_world_boss_narration,
    build_player,
    choose_boss_action,
    get_monthly_world_boss,
    get_weekly_boss,
    grant_raid_rewards,
    load_bosses,
    load_world_bosses,
    player_unique_skill_available,
    raid_party_size,
    resolve_raid_turn,
)
from Game.raid_views import (
    RaidLobbyView,
    RaidPublicView,
    RaidRaceSession,
    RaidTraineeView,
)
from Game.legend_views import DailyLegendRaceView
from Game.linking import link_player_identity
from Game.reward_corrections import repair_invalid_reward_transactions
from Game.reward_periods import (
    monthly_period_completed_at,
    weekly_period_completed_at,
)
from Game.rewards import initialize_reward_tables
from Game.stats import calculate_support_effect
from Game.star_pieces import (
    acquire_trainee,
    change_star_pieces,
    get_star_piece_balance,
    get_star_unlock_info,
    star_unlock_trainee,
)
from Game.teams import equip_trainee
from Game.unique_skills import get_unique_skill
from Game.titles import (
    equip_title,
    format_title_unlock_date,
    get_equipped_title,
    get_titles,
    title_image_path,
)
from Game.weekly_economy import process_weekly_report_economy
from club.historical_import import get_history_months, update_history
from club.monthly_report import generate_monthly_report
from club.sync import (
    apply_historical_onboarding_backfill,
    reconcile_completed_monthly_reports,
)
from club.member_status import (
    initialize_member_status_state,
    record_member_status_changes,
)
from app_core.project_config import require_project_config
from club.weekly_report import generate_weekly_report
from club.tracker import update_member_database


def _banner_29_test_fixture():
    banner = {
        "id": 30056,
        "display_number": 29,
        "start": 1767650400,
        "end": 1768946399,
        "lineup": {
            "790": [100101],
            "180": [100201],
            "15": [100602, 102302],
        },
        "pickups": [
            [100602, 7500, True],
            [102302, 7500, True],
            [102901, 7500, False],
        ],
    }
    card_lookup = {
        100101: {
            "id": 100101,
            "display_name": "Special Week (Original)",
            "rarity": 1,
        },
        100201: {
            "id": 100201,
            "display_name": "Silence Suzuka (Original)",
            "rarity": 2,
        },
        100602: {
            "id": 100602,
            "display_name": "Oguri Cap (Christmas)",
            "rarity": 3,
        },
        102302: {
            "id": 102302,
            "display_name": "Biwa Hayahide (Christmas)",
            "rarity": 3,
        },
    }
    return banner, card_lookup


def make_racer(*, team, slot, name, owner, position=100.0, finished=False):
    stats = {
        "speed": 800.0,
        "stamina": 800.0,
        "power": 800.0,
        "guts": 800.0,
        "wit": 800.0,
    }
    return RaceUma(
        owner_id=owner,
        team_number=team,
        team_slot=slot,
        trainee_card_id=owner * 10 + slot,
        display_name=name,
        current_stars=5,
        build_stats=dict(stats),
        aptitudes={
            "turf": "A",
            "dirt": "G",
            "sprint": "A",
            "mile": "A",
            "medium": "A",
            "long": "A",
        },
        mood="great",
        mood_modifier=0.2,
        race_stats=dict(stats),
        support_snapshot=[],
        position=position,
        stamina_maximum=800.0,
        stamina_remaining=800.0,
        finished=finished,
    )


class GachaRuntimeCacheRegressionTest(unittest.TestCase):
    @staticmethod
    def write_cache(directory):
        for settings in gacha_import.DATASETS.values():
            path = Path(directory) / settings["local_filename"]
            path.write_text('[{"id": 1}]', encoding="utf-8")

    def test_valid_runtime_cache_does_not_download_again(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            self.write_cache(temporary_directory)
            with (
                mock.patch("gacha.gacha_import.GACHA_DATA_DIR", temporary_directory),
                mock.patch("gacha.gacha_import.update_gacha_data") as update_mock,
            ):
                self.assertTrue(gacha_import.gacha_data_is_ready())
                self.assertFalse(gacha_import.ensure_gacha_data())
                update_mock.assert_not_called()

    def test_missing_runtime_cache_is_downloaded_before_use(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            def download():
                self.write_cache(temporary_directory)

            with (
                mock.patch("gacha.gacha_import.GACHA_DATA_DIR", temporary_directory),
                mock.patch(
                    "gacha.gacha_import.update_gacha_data",
                    side_effect=download,
                ) as update_mock,
            ):
                self.assertFalse(gacha_import.gacha_data_is_ready())
                self.assertTrue(gacha_import.ensure_gacha_data())
                self.assertTrue(gacha_import.gacha_data_is_ready())
                update_mock.assert_called_once_with()

    def test_hosted_cache_directory_can_live_outside_source_tree(self):
        root = Path(__file__).resolve().parents[1]
        modules = (
            root / "gacha" / "gacha_import.py",
            root / "gacha" / "gacha_banners.py",
            root / "gacha" / "gacha_names.py",
            root / "Game" / "stats.py",
        )
        for module in modules:
            with self.subTest(module=module.name):
                source = module.read_text(encoding="utf-8")
                self.assertIn("UMACLUB_GACHA_DATA_DIR", source)


class MemberStatusRegressionTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.state_path = Path(self.temporary_directory.name) / "member_status.json"

    def tearDown(self):
        self.temporary_directory.cleanup()

    @staticmethod
    def member(name, status="veteran"):
        return {"name": name, "status": status}

    def test_empty_startup_waits_for_first_populated_roster(self):
        state = initialize_member_status_state({}, self.state_path)

        self.assertFalse(state["initialized"])
        self.assertFalse(self.state_path.exists())

        events = record_member_status_changes(
            {
                "100": self.member("Existing Member"),
                "200": self.member("Another Member"),
            },
            self.state_path,
        )

        self.assertEqual(events, [])
        saved_state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertTrue(saved_state["initialized"])
        self.assertEqual(set(saved_state["members"]), {"100", "200"})

    def test_changes_after_baseline_are_announced(self):
        initial_roster = {"100": self.member("Existing Member")}
        initialize_member_status_state(initial_roster, self.state_path)

        joined_events = record_member_status_changes(
            {
                **initial_roster,
                "200": self.member("New Member", "new"),
            },
            self.state_path,
        )
        left_events = record_member_status_changes(
            {
                "100": self.member("Existing Member"),
                "200": self.member("New Member", "left"),
            },
            self.state_path,
        )
        rejoined_events = record_member_status_changes(
            {
                "100": self.member("Existing Member"),
                "200": self.member("New Member", "veteran"),
            },
            self.state_path,
        )

        self.assertEqual(joined_events[0]["event_type"], "joined")
        self.assertEqual(left_events[0]["event_type"], "left")
        self.assertEqual(rejoined_events[0]["event_type"], "rejoined")


class TrackerRejoinRegressionTest(unittest.TestCase):
    @staticmethod
    def _member(name, status="veteran"):
        return {
            "name": name,
            "join_date": "2026-01",
            "status": status,
            "excused": False,
            "new_member_excuse_until": None,
            "new_member_auto_excuse": False,
            "officer_notes": "",
        }

    def test_rejoining_veteran_is_auto_excused_without_losing_notes(self):
        members = {
            "123": {
                "name": "Returning Trainer",
                "join_date": "2026-01",
                "status": "left",
                "excused": False,
                "new_member_excuse_until": None,
                "new_member_auto_excuse": False,
                "officer_notes": "Keep this manual note.",
            }
        }
        payload = {
            "circle": {"last_updated": "2026-08-08T10:00:00Z"},
            "members": [
                {
                    "viewer_id": 123,
                    "trainer_name": "Returning Trainer",
                    "year": 2026,
                    "month": 8,
                    "last_updated": "2026-08-08T10:00:00Z",
                }
            ],
        }

        updated, veterans, left, new = update_member_database(payload, members)

        self.assertEqual((veterans, left, new), (1, 0, 0))
        self.assertTrue(updated["123"]["excused"])
        self.assertTrue(updated["123"]["new_member_auto_excuse"])
        self.assertEqual(updated["123"]["new_member_excuse_reason"], "rejoined")
        self.assertIn("Keep this manual note.", updated["123"]["officer_notes"])

    def test_first_roster_uses_historical_join_dates_without_excusing_veterans(self):
        payload = {
            "circle": {"last_updated": "2026-08-08T10:00:00Z", "member_count": 1},
            "members": [
                {
                    "viewer_id": 123,
                    "trainer_name": "Existing Veteran",
                    "year": 2026,
                    "month": 8,
                    "last_updated": "2026-08-08T10:00:00Z",
                }
            ],
        }

        updated, veterans, left, new = update_member_database(
            payload,
            {},
            join_dates={"123": "2026-01"},
        )

        self.assertEqual((veterans, left, new), (1, 0, 0))
        self.assertFalse(updated["123"]["excused"])
        self.assertFalse(updated["123"]["new_member_auto_excuse"])

    def test_delayed_historical_join_date_excuses_a_real_current_month_join(self):
        payload = {
            "circle": {"last_updated": "2026-08-08T10:00:00Z", "member_count": 1},
            "members": [
                {
                    "viewer_id": 123,
                    "trainer_name": "Recent Arrival",
                    "year": 2026,
                    "month": 8,
                    "last_updated": "2026-08-08T10:00:00Z",
                }
            ],
        }
        first, _veterans, _left, _new = update_member_database(payload, {})

        with mock.patch(
            "club.tracker.effective_data_datetime",
            return_value=datetime(2026, 8, 8),
        ):
            updated, veterans, left, new = update_member_database(
                payload,
                first,
                join_dates={"123": "2026-08"},
            )

        self.assertEqual((veterans, left, new), (0, 0, 1))
        self.assertTrue(updated["123"]["excused"])
        self.assertEqual(updated["123"]["new_member_excuse_reason"], "joined")
        self.assertEqual(updated["123"]["join_date"], "2026-08")

    def test_member_missing_from_complete_roster_is_marked_left(self):
        members = {
            "100": self._member("Still Here"),
            "200": self._member("Departed Trainer"),
        }
        payload = {
            "circle": {
                "last_updated": "2026-08-14T10:00:00Z",
                "member_count": 1,
            },
            "members": [
                {
                    "viewer_id": 100,
                    "trainer_name": "Still Here",
                    "year": 2026,
                    "month": 8,
                    "last_updated": "2026-08-14T10:00:00Z",
                }
            ],
        }

        updated, veterans, left, new = update_member_database(payload, members)

        self.assertEqual((veterans, left, new), (1, 1, 0))
        self.assertEqual(updated["100"]["status"], "veteran")
        self.assertEqual(updated["200"]["status"], "left")

    def test_incomplete_roster_does_not_mark_absent_members_left(self):
        members = {
            "100": self._member("Still Here"),
            "200": self._member("Do Not Remove Yet"),
        }
        payload = {
            "circle": {
                "last_updated": "2026-08-14T10:00:00Z",
                "member_count": 2,
            },
            "members": [
                {
                    "viewer_id": 100,
                    "trainer_name": "Still Here",
                    "year": 2026,
                    "month": 8,
                    "last_updated": "2026-08-14T10:00:00Z",
                }
            ],
        }

        updated, _veterans, _left, _new = update_member_database(payload, members)

        self.assertEqual(updated["200"]["status"], "veteran")

    def test_confirmed_empty_roster_marks_every_member_left(self):
        members = {
            "100": self._member("Former One"),
            "200": self._member("Former Two", "new"),
        }

        updated, veterans, left, new = update_member_database(
            {"circle": {"member_count": 0}, "members": []},
            members,
        )

        self.assertEqual((veterans, left, new), (0, 2, 0))
        self.assertEqual(updated["100"]["status"], "left")
        self.assertEqual(updated["200"]["status"], "left")


class TemporaryGameDatabaseTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(
            Path(self.temporary_directory.name) / "game_data.db"
        )
        database.initialize_database()
        database.initialize_extended_feature_tables()
        initialize_held_item_tables()
        initialize_reward_tables()
        initialize_legend_tables()
        now = datetime.now(timezone.utc).isoformat()
        with database.database_connection() as connection:
            connection.execute("""
                UPDATE game_metadata
                SET value = '2000-01-01T00:00:00+00:00'
                WHERE key = 'economy_launch_timestamp'
                """)
            for user_id, viewer_id in (
                (1, "viewer-1"),
                (2, "viewer-2"),
                (3, "viewer-3"),
            ):
                connection.execute(
                    """
                    INSERT INTO players (
                        user_id,
                        club_viewer_id,
                        display_name,
                        carats,
                        created_at,
                        updated_at,
                        economy_started_at,
                        last_seen_at,
                        last_viewer_id
                    )
                    VALUES (?, ?, ?, 10000, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        viewer_id,
                        f"Player {user_id}",
                        now,
                        now,
                        now,
                        now,
                        viewer_id,
                    ),
                )

    def tearDown(self):
        database.DATABASE_PATH = self.original_database_path
        self.temporary_directory.cleanup()

    def balances(self):
        with database.database_connection() as connection:
            return {
                int(row["user_id"]): int(row["carats"])
                for row in connection.execute("SELECT user_id, carats FROM players")
            }

    def test_new_player_accounts_start_with_zero_carats(self):
        create_player(999, "Newly Linked Trainer", club_viewer_id="viewer-999")
        self.assertEqual(get_player(999)["carats"], 0)

    @mock.patch("club.sync._apply_monthly_award_counters")
    @mock.patch("club.sync.save_report")
    @mock.patch("club.sync.save_monthly_awards")
    @mock.patch(
        "club.sync.generate_monthly_report",
        return_value={"month": "2026-08", "club_rank": 216},
    )
    @mock.patch(
        "club.sync.calculate_awards",
        return_value={
            "MVP": {"winner": None},
            "FMVP": None,
            "ROM": None,
            "MIP": None,
            "CPOM": None,
            "POM": {"winner": None},
        },
    )
    @mock.patch("club.sync.snapshot_is_finalized", return_value=True)
    @mock.patch("club.sync.month_is_complete", return_value=True)
    def test_completed_month_without_a_report_is_reconciled(
        self,
        _month_complete,
        _snapshot_finalized,
        _calculate_awards,
        generate_report,
        _save_awards,
        save_report,
        apply_counters,
    ):
        monthly_awards = {}
        monthly_reports = {}

        reconciled = reconcile_completed_monthly_reports(
            club_id=1,
            historical_months={
                "2026-08": {
                    "circle": {"monthly_rank": 216},
                    "members": [],
                }
            },
            members_db={},
            monthly_awards=monthly_awards,
            monthly_reports=monthly_reports,
            strikes_db={},
            monthly_strike_history={},
            club_history={"2026-08": {"rank": 216}},
            weekly_results={},
            policy_snapshots={},
        )

        self.assertEqual(reconciled, ["2026-08"])
        self.assertIn("2026-08", monthly_awards)
        self.assertIn("2026-08", monthly_reports)
        generate_report.assert_called_once()
        save_report.assert_called_once()
        apply_counters.assert_called_once()

    def test_monthly_report_preserves_recorded_rank_when_snapshot_rank_is_missing(self):
        report = generate_monthly_report(
            "2026-08",
            {
                "2026-08": {
                    "MVP": {"winner": None},
                    "FMVP": None,
                    "ROM": None,
                    "MIP": None,
                    "CPOM": None,
                    "POM": {"winner": None},
                }
            },
            {},
            {},
            {},
            {"2026-08": {"rank": 216}},
            {"circle": {"monthly_rank": None}, "members": []},
        )

        self.assertIsNotNone(report)
        self.assertEqual(report["club_rank"], 216)

    def test_monthly_report_defers_when_no_rank_is_available(self):
        report = generate_monthly_report(
            "2026-08",
            {
                "2026-08": {
                    "MVP": {"winner": None},
                    "FMVP": None,
                    "ROM": None,
                    "MIP": None,
                    "CPOM": None,
                    "POM": {"winner": None},
                }
            },
            {},
            {},
            {},
            {},
            {"circle": {}, "members": []},
        )

        self.assertIsNone(report)

    def test_historical_onboarding_rewards_months_without_weekly_discipline(self):
        now = datetime.now(timezone.utc).isoformat()
        with database.database_connection() as connection:
            club_id = connection.execute(
                """
                INSERT INTO clubs (
                    circle_id, club_name, status, created_at, updated_at
                ) VALUES ('onboarding-club', 'Onboarding Club', 'active', ?, ?)
                """,
                (now, now),
            ).lastrowid

        def month_payload(rank, multiplier):
            return {
                "circle": {"monthly_rank": rank},
                "members": [
                    {
                        "viewer_id": "viewer-1",
                        "trainer_name": "Player 1",
                        "daily_fans": [100, 100 + multiplier],
                    },
                    {
                        "viewer_id": "viewer-2",
                        "trainer_name": "Player 2",
                        "daily_fans": [100, 100 + multiplier // 2],
                    },
                ],
            }

        upsert_snapshot(
            club_id,
            "2026-06",
            month_payload(800, 600),
            snapshot_type="historical_final",
            finalized=True,
        )
        upsert_snapshot(
            club_id,
            "2026-07",
            month_payload(700, 900),
            snapshot_type="historical_final",
            finalized=True,
        )
        history = load_historical_months(club_id)
        members = {
            "viewer-1": {
                "awards": {"MVP": 0, "FMVP": 0, "ROM": False, "MIP": 0, "CPOM": 0, "POM": 0},
            },
            "viewer-2": {
                "awards": {"MVP": 0, "FMVP": 0, "ROM": False, "MIP": 0, "CPOM": 0, "POM": 0},
            },
        }
        monthly_awards = {}
        monthly_reports = {}
        before = self.balances()
        with mock.patch("club.sync.effective_data_date", return_value=date(2026, 8, 18)), mock.patch(
            "club.sync.get_history_months",
            return_value=[(2026, 6), (2026, 7), (2026, 8)],
        ):
            first = apply_historical_onboarding_backfill(
                club_id=club_id,
                historical_months=history,
                members_db=members,
                monthly_awards=monthly_awards,
                monthly_reports=monthly_reports,
                club_history={"2026-06": {"rank": 800}, "2026-07": {"rank": 700}},
            )
            after_first = self.balances()
            second = apply_historical_onboarding_backfill(
                club_id=club_id,
                historical_months=history,
                members_db=members,
                monthly_awards=monthly_awards,
                monthly_reports=monthly_reports,
                club_history={"2026-06": {"rank": 800}, "2026-07": {"rank": 700}},
            )

        self.assertTrue(first["complete"])
        self.assertEqual(first["processed_months"], 2)
        self.assertFalse(second["attempted"])
        self.assertEqual(second["processed_months"], 0)
        self.assertGreater(after_first[1], before[1])
        self.assertGreater(after_first[2], before[2])
        self.assertEqual(self.balances(), after_first)
        stored_reports = load_monthly_reports(club_id)
        self.assertEqual(set(stored_reports), {"2026-06", "2026-07"})
        self.assertTrue(all(report["suppress_delivery"] for report in stored_reports.values()))
        self.assertTrue(all(report["historical_onboarding_backfill"] for report in stored_reports.values()))
        self.assertTrue(all(report["strike_count"] is None for report in stored_reports.values()))

    def test_historical_onboarding_rewards_queue_until_the_trainer_links(self):
        now = datetime.now(timezone.utc).isoformat()
        with database.database_connection() as connection:
            club_id = connection.execute(
                """
                INSERT INTO clubs (
                    circle_id, club_name, status, created_at, updated_at
                ) VALUES ('pending-reward-club', 'Pending Reward Club', 'active', ?, ?)
                """,
                (now, now),
            ).lastrowid

        report = {
            "month": "2026-06",
            "club_rank": 800,
            "club_tier": "A",
            "economy_members": [
                {"viewer_id": "viewer-later", "name": "Links Later"}
            ],
            "awards": {},
        }
        summary = process_monthly_report_economy(
            month_key="2026-06",
            report=report,
            club_id=club_id,
            allow_historical_backfill=True,
        )

        self.assertEqual(summary["club_tier_rewards"], 0)
        self.assertEqual(summary["unlinked_players_queued"], 1)
        with database.database_connection() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM club_pending_historical_rewards"
                ).fetchone()[0],
                1,
            )

        create_player(944, "Links Later")
        link_player_identity(944, "viewer-later")

        self.assertEqual(
            get_player(944)["carats"],
            MONTHLY_CLUB_RANK_REWARDS["A"],
        )
        with database.database_connection() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM club_pending_historical_rewards"
                ).fetchone()[0],
                0,
            )

    def test_every_trainee_acquisition_awards_star_pieces_even_when_new(self):
        now = datetime.now(timezone.utc).isoformat()
        with database.database_connection() as connection:
            first = acquire_trainee(
                connection,
                user_id=1,
                result={"id": 990001, "rarity": 3, "pickup": False},
                now=now,
                spotlight_eligible=False,
                reference_type="test_acquisition",
                reference_id="new",
            )
            selector = acquire_trainee(
                connection,
                user_id=1,
                result={"id": 990002, "rarity": 3, "pickup": False},
                now=now,
                spotlight_eligible=False,
                reference_type="trainee_selector",
                reference_id="selector",
                star_piece_reward=60,
            )
            exchange = acquire_trainee(
                connection,
                user_id=1,
                result={"id": 990003, "rarity": 3, "pickup": True},
                now=now,
                spotlight_eligible=False,
                reference_type="trainee_acquisition",
                reference_id="exchange",
                star_piece_reward=90,
            )
        self.assertTrue(first["newly_unlocked"])
        self.assertEqual(first["star_pieces_awarded"], 60)
        self.assertTrue(selector["newly_unlocked"])
        self.assertEqual(selector["star_pieces_awarded"], 60)
        self.assertTrue(exchange["newly_unlocked"])
        self.assertEqual(exchange["star_pieces_awarded"], 90)
        self.assertEqual(get_star_piece_balance(1, 990001), 60)
        self.assertEqual(get_star_piece_balance(1, 990002), 60)
        self.assertEqual(get_star_piece_balance(1, 990003), 90)

    def test_locked_trainee_unlock_costs_are_25_50_and_150_pieces(self):
        for base_stars, expected_cost in ((1, 25), (2, 50), (3, 150)):
            card_id = 991000 + base_stars
            with self.subTest(base_stars=base_stars):
                with database.database_connection() as connection:
                    change_star_pieces(
                        connection,
                        user_id=1,
                        card_id=card_id,
                        amount=expected_cost,
                        reason="Unlock cost regression setup",
                        reference_type="test_unlock_balance",
                        reference_id=str(card_id),
                    )

                before = get_star_unlock_info(1, card_id, base_stars)
                self.assertFalse(before["owned"])
                self.assertEqual(before["cost"], expected_cost)
                self.assertTrue(before["can_unlock"])

                result = star_unlock_trainee(
                    1,
                    card_id,
                    base_stars,
                    expected_target_stars=base_stars,
                )
                self.assertEqual(result["completed_action"], "unlock")
                self.assertEqual(result["current_stars"], base_stars)
                self.assertEqual(get_star_piece_balance(1, card_id), 0)

    def test_banner_29_has_exact_rates_and_only_true_pickups_are_featured(self):
        banner, card_lookup = _banner_29_test_fixture()
        with mock.patch(
            "gacha.gacha_engine.get_card_lookup",
            return_value=card_lookup,
        ):
            pool = build_weighted_pool(banner, "trainee")
        self.assertEqual(
            get_pickup_ids(
                {"pickups": [[100602, 7500, True], [102901, 7500, False]]}
            ),
            {100602},
        )
        self.assertEqual(get_pickup_ids(banner), {100602, 102302})
        self.assertEqual(
            calculate_rarity_rates(pool),
            {1: 0.79, 2: 0.18, 3: 0.03},
        )
        pickup_names = {
            card["display_name"] for card in pool if card["pickup"]
        }
        self.assertEqual(
            pickup_names,
            {"Oguri Cap (Christmas)", "Biwa Hayahide (Christmas)"},
        )

    def test_all_club_rank_tiers_include_the_lower_ranks(self):
        self.assertEqual(get_club_tier(10), "SS")
        self.assertEqual(get_club_tier(7000), "C+")
        self.assertEqual(get_club_tier(10000), "C")
        self.assertEqual(get_club_tier(10001), "D+")

    def test_enhanced_pull_uses_the_session_banner_not_the_newest_banner(self):
        banner, _ = _banner_29_test_fixture()
        with (
            mock.patch("Game.real_gacha.get_banner", return_value=banner),
            mock.patch("Game.real_gacha.build_weighted_pool", return_value=[]),
            mock.patch(
                "Game.real_gacha.roll_enhanced_batch",
                return_value=[],
            ) as enhanced_roll,
        ):
            session = PermanentGachaSession(1, "trainee", 29)
            session.generate_enhanced_results(10)
        self.assertIs(
            enhanced_roll.call_args.kwargs["banner"],
            session.banner_data,
        )
        self.assertEqual(enhanced_roll.call_args.args, ("trainee", 10))

    def test_world_boss_rotation_does_not_repeat_across_months(self):
        with mock.patch(
            "Game.raid_bosses.effective_data_date",
            return_value=date(2026, 6, 29),
        ):
            june_boss = get_monthly_world_boss()
        with mock.patch(
            "Game.raid_bosses.effective_data_date",
            return_value=date(2026, 7, 29),
        ):
            july_boss = get_monthly_world_boss()
        self.assertNotEqual(june_boss["boss_id"], july_boss["boss_id"])

    def test_weekly_raid_rotation_does_not_repeat_across_months(self):
        with mock.patch(
            "Game.raid_bosses.effective_data_date",
            return_value=date(2026, 6, 28),
        ):
            june_week_four = get_weekly_boss()
        with mock.patch(
            "Game.raid_bosses.effective_data_date",
            return_value=date(2026, 7, 1),
        ):
            july_week_one = get_weekly_boss()
        self.assertNotEqual(
            june_week_four["boss_id"],
            july_week_one["boss_id"],
        )

    def test_one_time_negative_balance_conversion_is_audited_and_idempotent(self):
        with database.database_connection() as connection:
            connection.execute("UPDATE players SET carats = -500 WHERE user_id = 1")
        first = repair_negative_balances()
        second = repair_negative_balances()
        self.assertEqual(first[0]["before"], -500)
        self.assertEqual(first[0]["after"], 0)
        self.assertEqual(second, [])
        self.assertEqual(self.balances()[1], 0)
        with database.database_connection() as connection:
            transaction = connection.execute(
                """
                SELECT amount, balance_before, balance_after
                FROM carat_transactions
                WHERE
                    user_id = 1
                    AND reference_type = 'negative_balance_conversion'
                """
            ).fetchone()
        self.assertEqual(
            dict(transaction),
            {
                "amount": 500,
                "balance_before": -500,
                "balance_after": 0,
            },
        )

    def test_replacing_an_equipped_uma_transfers_the_deck_and_held_item(self):
        now = datetime.now(timezone.utc).isoformat()
        old_card_id = 100101
        new_card_id = 100201
        with database.database_connection() as connection:
            for card_id in (old_card_id, new_card_id):
                connection.execute(
                    """
                    INSERT INTO trainee_inventory (
                        user_id,
                        card_id,
                        copies_owned,
                        duplicates_spent,
                        current_stars,
                        base_stars,
                        first_obtained_at,
                        updated_at
                    )
                    VALUES (1, ?, 1, 0, 3, 3, ?, ?)
                    """,
                    (card_id, now, now),
                )
            connection.execute(
                """
                INSERT INTO teams (
                    user_id,
                    slot_number,
                    trainee_card_id,
                    updated_at
                )
                VALUES (1, 1, ?, ?)
                """,
                (old_card_id, now),
            )
            for deck_slot in range(1, 7):
                support_id = 9000 + deck_slot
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
                    VALUES (1, ?, 1, 0, ?, ?)
                    """,
                    (support_id, now, now),
                )
                connection.execute(
                    """
                    INSERT INTO support_decks (
                        user_id,
                        team_slot,
                        deck_slot,
                        support_id,
                        limit_break,
                        updated_at
                    )
                    VALUES (1, 1, ?, ?, 0, ?)
                    """,
                    (deck_slot, support_id, now),
                )
            connection.execute(
                """
                INSERT INTO trainee_held_items (
                    user_id,
                    card_id,
                    item_key,
                    item_data,
                    equipped_at
                )
                VALUES
                    (1, ?, 'bullet_shot', '{"source":"old"}', ?),
                    (1, ?, 'aptitude_enhancement_manual', '{"stat":"speed"}', ?)
                """,
                (old_card_id, now, new_card_id, now),
            )

        with (
            mock.patch("Game.stats.get_character_id", side_effect=lambda value: value),
            mock.patch("Game.stats.cache_uma_stats", return_value={}),
        ):
            equip_trainee(1, 1, new_card_id)

        with database.database_connection() as connection:
            team = connection.execute(
                """
                SELECT trainee_card_id
                FROM teams
                WHERE user_id = 1 AND slot_number = 1
                """
            ).fetchone()
            deck = connection.execute(
                """
                SELECT support_id
                FROM support_decks
                WHERE user_id = 1 AND team_slot = 1
                ORDER BY deck_slot
                """
            ).fetchall()
            held_item = connection.execute(
                """
                SELECT card_id, item_key, item_data
                FROM trainee_held_items
                WHERE user_id = 1
                """
            ).fetchone()
            returned_item = connection.execute(
                """
                SELECT quantity
                FROM items
                WHERE
                    user_id = 1
                    AND item_key = 'aptitude_enhancement_manual'
                """
            ).fetchone()
        self.assertEqual(int(team["trainee_card_id"]), new_card_id)
        self.assertEqual(
            [int(row["support_id"]) for row in deck],
            list(range(9001, 9007)),
        )
        self.assertEqual(
            dict(held_item),
            {
                "card_id": new_card_id,
                "item_key": "bullet_shot",
                "item_data": '{"source":"old"}',
            },
        )
        self.assertEqual(int(returned_item["quantity"]), 1)

    def test_trainee_can_equip_two_held_items_and_remove_one_slot(self):
        now = datetime.now(timezone.utc).isoformat()
        card_id = 100101
        item_keys = (
            TREMENDOUS_MACHINE_ITEM_KEY,
            THE_REST_NOWHERE_ITEM_KEY,
            A_PERFECT_VICTORY_ITEM_KEY,
        )
        with database.database_connection() as connection:
            connection.execute(
                "INSERT INTO trainee_inventory (user_id,card_id,copies_owned,duplicates_spent,"
                "current_stars,base_stars,first_obtained_at,updated_at) VALUES (1,?,1,0,3,3,?,?)",
                (card_id, now, now),
            )
            for item_key in item_keys:
                connection.execute(
                    """
                    INSERT INTO items (user_id, item_key, quantity, updated_at)
                    VALUES (1, ?, 1, ?)
                    """,
                    (item_key, now),
                )

        for item_key in item_keys[:2]:
            equip_held_item(1, card_id, item_key)

        equipped = get_held_items(1, card_id)
        self.assertEqual(
            [(item["item_key"], int(item["slot_number"])) for item in equipped],
            [(TREMENDOUS_MACHINE_ITEM_KEY, 1), (THE_REST_NOWHERE_ITEM_KEY, 2)],
        )

        with self.assertRaisesRegex(ValueError, "two held items"):
            equip_held_item(1, card_id, A_PERFECT_VICTORY_ITEM_KEY)

        unequip_held_item(1, card_id, 1)
        self.assertEqual(
            [(item["item_key"], int(item["slot_number"])) for item in get_held_items(1, card_id)],
            [(THE_REST_NOWHERE_ITEM_KEY, 2)],
        )
        with database.database_connection() as connection:
            quantity = connection.execute(
                """
                SELECT quantity FROM items
                WHERE user_id = 1 AND item_key = ?
                """,
                (TREMENDOUS_MACHINE_ITEM_KEY,),
            ).fetchone()["quantity"]
        self.assertEqual(int(quantity), 1)

    def test_aptitude_manual_never_offers_an_s_grade_target(self):
        selectable = selectable_aptitude_boosts(
            {
                "turf": "S",
                "dirt": "A",
                "sprint": "B",
                "medium": "S",
            }
        )
        self.assertEqual(selectable, ["dirt", "sprint"])

    def test_scenario_link_reload_never_unequips_without_a_real_list_change(self):
        """A container restart must establish, not erase, the scenario baseline."""
        now = datetime.now(timezone.utc).isoformat()
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            linked_cards_path = root / "scenario_linked_cards.json"
            state_path = root / "legacy_state.json"
            linked_cards_path.write_text(
                json.dumps({"support_card_ids": [9001]}),
                encoding="utf-8",
            )
            with database.database_connection() as connection:
                for deck_slot, support_id in ((1, 9001), (2, 9002)):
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
                        VALUES (1, ?, 1, 0, ?, ?)
                        """,
                        (support_id, now, now),
                    )
                    connection.execute(
                        """
                        INSERT INTO support_decks (
                            user_id,
                            team_slot,
                            deck_slot,
                            support_id,
                            limit_break,
                            updated_at
                        )
                        VALUES (1, 1, ?, ?, 0, ?)
                        """,
                        (deck_slot, support_id, now),
                    )

            with (
                mock.patch.object(
                    scenario_links,
                    "SCENARIO_LINK_PATH",
                    linked_cards_path,
                ),
                mock.patch.object(scenario_links, "SCENARIO_STATE_PATH", state_path),
                mock.patch.object(
                    scenario_links,
                    "build_support_name_lookup",
                    return_value={9001: {"type": "friend"}, 9002: {"type": "group"}},
                ),
            ):
                first = scenario_links.sync_scenario_link_changes()
                second = scenario_links.sync_scenario_link_changes()

                linked_cards_path.write_text("{not valid json", encoding="utf-8")
                invalid = scenario_links.sync_scenario_link_changes()
                linked_cards_path.write_text('{"support_card_id": []}', encoding="utf-8")
                missing_list = scenario_links.sync_scenario_link_changes()
                self.assertIsNotNone(missing_list["configuration_error"])
                self.assertEqual(missing_list["unequipped_instances"], 0)
                with database.database_connection() as connection:
                    after_invalid = connection.execute(
                        """
                        SELECT deck_slot, support_id
                        FROM support_decks
                        WHERE user_id = 1 AND team_slot = 1
                        ORDER BY deck_slot
                        """
                    ).fetchall()

                linked_cards_path.write_text(
                    json.dumps({"support_card_ids": [9002]}),
                    encoding="utf-8",
                )
                changed = scenario_links.sync_scenario_link_changes()

            with database.database_connection() as connection:
                deck_rows = connection.execute(
                    """
                    SELECT deck_slot, support_id
                    FROM support_decks
                    WHERE user_id = 1 AND team_slot = 1
                    ORDER BY deck_slot
                    """
                ).fetchall()

        self.assertTrue(first["initialized"])
        self.assertEqual(first["unequipped_instances"], 0)
        self.assertEqual(second["changed_card_ids"], [])
        self.assertEqual(second["unequipped_instances"], 0)
        self.assertIsNotNone(invalid["configuration_error"])
        self.assertEqual(invalid["unequipped_instances"], 0)
        self.assertEqual(
            [(int(row["deck_slot"]), int(row["support_id"])) for row in after_invalid],
            [(1, 9001), (2, 9002)],
        )
        self.assertEqual(changed["changed_card_ids"], [9001, 9002])
        self.assertEqual(changed["unequipped_instances"], 2)
        self.assertEqual(
            [(int(row["deck_slot"]), row["support_id"]) for row in deck_rows],
            [(1, None), (2, None)],
        )

    def test_haiseiko_first_clear_grants_the_item_and_title(self):
        reward = grant_raid_rewards(
            [{"user_id": 1}],
            load_bosses()["haiseiko"],
        )
        self.assertEqual(reward[0]["carats"], 6000)
        self.assertTrue(reward[0]["first_clear"])
        with database.database_connection() as connection:
            item = connection.execute(
                """
                SELECT quantity
                FROM items
                WHERE user_id = 1 AND item_key = 'little_miss_monster'
                """
            ).fetchone()
            title = connection.execute(
                """
                SELECT display_name, image_filename, unlock_requirement
                FROM player_titles
                WHERE user_id = 1 AND title_key = 'the_monster_of_local_racing'
                """
            ).fetchone()
        self.assertEqual(int(item["quantity"]), 1)
        self.assertEqual(
            dict(title),
            {
                "display_name": "The Monster of Local Racing",
                "image_filename": "Monster of Local Racing.png",
                "unlock_requirement": "Clear the Weekly Raid against Haiseiko.",
            },
        )

    def test_world_boss_first_clear_grants_sixty_thousand_and_both_unlocks(self):
        boss = load_world_bosses()["secretariat"]
        reward = grant_raid_rewards([{"user_id": 1}], boss)
        self.assertEqual(reward[0]["carats"], 60000)
        self.assertTrue(reward[0]["first_clear"])
        with database.database_connection() as connection:
            item = connection.execute(
                """
                SELECT quantity
                FROM items
                WHERE user_id = 1 AND item_key = 'tremendous_machine'
                """
            ).fetchone()
            title = connection.execute(
                """
                SELECT display_name
                FROM player_titles
                WHERE user_id = 1
                    AND title_key = '32_l_margin'
                """
            ).fetchone()
        self.assertEqual(int(item["quantity"]), 1)
        self.assertEqual(title["display_name"], "32 L Margin")

    def test_legend_matchup_title_records_its_unlock_requirement(self):
        encounter = {
            "title": {
                "key": "history_test",
                "display_name": "History Test",
                "image_filename": None,
                "unlock_requirement": "Rewrite a configured Legend race.",
            }
        }
        reward = record_legend_victory(
            1,
            {
                "date": "2026-07-25",
                "display_name": "Test Legend",
            },
            encounter,
        )
        title = next(
            title for title in get_titles(1) if title["title_key"] == "history_test"
        )
        self.assertEqual(reward["title_granted"], "History Test")
        self.assertEqual(
            title["unlock_requirement"],
            "Rewrite a configured Legend race.",
        )

    def test_maintenance_mode_persists_in_the_database(self):
        self.assertFalse(maintenance_is_enabled())
        set_maintenance_mode(True, 1)
        self.assertTrue(maintenance_is_enabled())
        set_maintenance_mode(False, 1)
        self.assertFalse(maintenance_is_enabled())

    def test_title_names_dates_and_legacy_key_migration(self):
        unlocked_at = "2026-07-23T14:11:10.384004+00:00"
        with database.database_connection() as connection:
            connection.execute(
                """
                INSERT INTO player_titles (
                    user_id,
                    title_key,
                    display_name,
                    image_filename,
                    unlocked_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    1,
                    "shatterer_37_year_record",
                    "Shatterer of the 37-Year Record",
                    "Shatterer of the 37-Year Record.png",
                    unlocked_at,
                ),
            )
            connection.execute(
                """
                INSERT INTO equipped_titles (user_id, title_key, updated_at)
                VALUES (?, ?, ?)
                """,
                (1, "shatterer_37_year_record", unlocked_at),
            )

        database.initialize_extended_feature_tables()

        titles = get_titles(1)
        self.assertEqual(len(titles), 1)
        self.assertEqual(
            titles[0]["title_key"],
            "shatterer_of_the_37-year_record",
        )
        self.assertEqual(
            format_title_unlock_date(titles[0]["unlocked_at"]),
            "23/07/2026",
        )
        equipped = equip_title(1, "shatterer OF the 37-Year Record")
        self.assertEqual(
            equipped["title_key"],
            "shatterer_of_the_37-year_record",
        )
        self.assertEqual(
            get_equipped_title(1)["title_key"],
            "shatterer_of_the_37-year_record",
        )

    def test_finalized_legend_title_names_migrate_without_losing_ownership(self):
        unlocked_at = "2026-07-24T08:00:00+00:00"
        with database.database_connection() as connection:
            connection.execute(
                """
                INSERT INTO player_titles (
                    user_id,
                    title_key,
                    display_name,
                    image_filename,
                    unlock_requirement,
                    unlocked_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    "a_princesss_first_crown",
                    "A Princess's First Crown",
                    "A Princess's First Crown.png",
                    "Old requirement.",
                    unlocked_at,
                ),
            )
            connection.execute(
                """
                INSERT INTO equipped_titles (user_id, title_key, updated_at)
                VALUES (?, ?, ?)
                """,
                (1, "a_princesss_first_crown", unlocked_at),
            )

        database.initialize_extended_feature_tables()

        title = next(
            title
            for title in get_titles(1)
            if title["title_key"] == "the_princess_in_pandoras_box"
        )
        self.assertEqual(
            title["display_name"],
            "The Princess in Pandora's Box",
        )
        self.assertEqual(
            title["image_filename"],
            "The Princess in Pandora's Box.png",
        )
        self.assertEqual(
            get_equipped_title(1)["title_key"],
            "the_princess_in_pandoras_box",
        )
        self.assertNotIn(
            "a_princesss_first_crown",
            {title["title_key"] for title in get_titles(1)},
        )

    def test_attempt_reservations_refund_once(self):
        reserve_attempts(
            mode="legend",
            session_id="legend-session",
            user_ids=[1],
            attempt_date="2026-07-24",
        )
        self.assertEqual(
            refund_attempt_session(
                mode="legend",
                session_id="legend-session",
            ),
            1,
        )
        self.assertEqual(
            refund_attempt_session(
                mode="legend",
                session_id="legend-session",
            ),
            0,
        )
        reserve_attempts(
            mode="raid",
            session_id="raid-session",
            user_ids=[1, 2, 3],
            attempt_date="2026-07-24",
        )
        self.assertEqual(restore_interrupted_attempts(), 3)
        with database.database_connection() as connection:
            attempts = connection.execute("""
                SELECT SUM(attempts_used) AS total
                FROM raid_attempts
                """).fetchone()
        self.assertEqual(int(attempts["total"]), 0)

    def test_attempt_reservations_increment_existing_progress(self):
        """Counter upserts must work after the first Legend/Raid attempt."""
        legend_date = "2026-07-25"
        reserve_attempts(
            mode="legend",
            session_id="legend-first",
            user_ids=[1],
            attempt_date=legend_date,
        )
        reserve_attempts(
            mode="legend",
            session_id="legend-second",
            user_ids=[1],
            attempt_date=legend_date,
        )
        with database.database_connection() as connection:
            legend_attempts = connection.execute(
                """
                SELECT attempts_used
                FROM daily_legend_progress
                WHERE user_id = ? AND legend_date = ?
                """,
                (1, legend_date),
            ).fetchone()
        self.assertEqual(int(legend_attempts["attempts_used"]), 2)

    def test_daily_legend_first_clear_reward_is_atomic_and_idempotent(self):
        legend = {
            "date": "2026-07-24",
            "display_name": "Test Legend",
        }
        before = self.balances()[1]
        first = record_legend_victory(1, legend)
        second = record_legend_victory(1, legend)
        self.assertTrue(first["reward_granted"])
        self.assertFalse(second["reward_granted"])
        self.assertEqual(
            self.balances()[1],
            before + first["carats"],
        )
        with database.database_connection() as connection:
            progress = connection.execute("""
                SELECT cleared, reward_claimed
                FROM daily_legend_progress
                WHERE user_id = 1 AND legend_date = '2026-07-24'
                """).fetchone()
            transactions = connection.execute("""
                SELECT COUNT(*) AS total
                FROM carat_transactions
                WHERE
                    user_id = 1
                    AND reference_type = 'daily_legend_clear'
                    AND reference_id = '2026-07-24'
                """).fetchone()
        self.assertEqual(
            (int(progress["cleared"]), int(progress["reward_claimed"])),
            (1, 1),
        )
        self.assertEqual(int(transactions["total"]), 1)

    def test_each_historical_legend_matchup_has_its_own_first_clear_bonus(self):
        legend = {
            "card_id": 102501,
            "date": "2026-07-24",
            "display_name": "Manhattan Cafe (Original)",
        }
        shared_title = {
            "key": "the_road_past_the_cafe",
            "display_name": "The Road Past the Cafe",
            "image_filename": None,
            "unlock_requirement": "Test requirement.",
        }
        jungle_encounter = {
            "challenger_char_id": 1094,
            "title": shared_title,
        }
        dantsu_encounter = {
            "challenger_char_id": 1092,
            "title": shared_title,
        }
        before = self.balances()[1]

        jungle_first = record_legend_victory(
            1,
            legend,
            jungle_encounter,
        )
        dantsu_first = record_legend_victory(
            1,
            legend,
            dantsu_encounter,
        )
        jungle_repeat = record_legend_victory(
            1,
            legend,
            jungle_encounter,
        )

        self.assertEqual(jungle_first["daily_carats"], 600)
        self.assertEqual(
            jungle_first["matchup_carats"],
            LEGEND_MATCHUP_FIRST_CLEAR_CARATS,
        )
        self.assertEqual(jungle_first["carats"], 1500)
        self.assertEqual(
            jungle_first["title_granted"],
            "The Road Past the Cafe",
        )
        self.assertEqual(dantsu_first["daily_carats"], 0)
        self.assertEqual(
            dantsu_first["matchup_carats"],
            LEGEND_MATCHUP_FIRST_CLEAR_CARATS,
        )
        self.assertIsNone(dantsu_first["title_granted"])
        self.assertEqual(jungle_repeat["carats"], 0)
        self.assertEqual(
            self.balances()[1],
            before + 600 + (2 * LEGEND_MATCHUP_FIRST_CLEAR_CARATS),
        )

        with database.database_connection() as connection:
            matchup_clears = connection.execute(
                """
                SELECT challenger_char_id
                FROM legend_matchup_clears
                WHERE user_id = 1 AND legend_card_id = 102501
                ORDER BY challenger_char_id
                """
            ).fetchall()
            transactions = connection.execute(
                """
                SELECT reference_id, amount
                FROM carat_transactions
                WHERE
                    user_id = 1
                    AND reference_type = 'legend_matchup_first_clear'
                ORDER BY reference_id
                """
            ).fetchall()
        self.assertEqual(
            [int(row["challenger_char_id"]) for row in matchup_clears],
            [1092, 1094],
        )
        self.assertEqual(
            [(row["reference_id"], int(row["amount"])) for row in transactions],
            [
                ("102501:1092", LEGEND_MATCHUP_FIRST_CLEAR_CARATS),
                ("102501:1094", LEGEND_MATCHUP_FIRST_CLEAR_CARATS),
            ],
        )

    def test_historical_matchup_requires_a_configured_character_pair(self):
        legend = {
            "card_id": 102501,
            "date": "2026-07-24",
            "display_name": "Manhattan Cafe (Original)",
        }
        encounter_without_character = {
            "title": {
                "key": "test_title",
                "display_name": "Test Title",
            }
        }
        reward = record_legend_victory(
            1,
            legend,
            encounter_without_character,
        )
        self.assertEqual(reward["daily_carats"], 600)
        self.assertEqual(reward["matchup_carats"], 0)

    def test_weekly_rewards_penalties_and_excuses_are_applied_once(self):
        report = {
            "month": "2026-07",
            "week": "week3",
            "created_at": "2026-07-24T00:00:00+00:00",
            "economy_members": [
                {
                    "viewer_id": "viewer-1",
                    "name": "Player 1",
                    "weekly_gain": 150,
                    "quota_percentage": 150.0,
                    "excused": False,
                },
                {
                    "viewer_id": "viewer-2",
                    "name": "Player 2",
                    "weekly_gain": 0,
                    "quota_percentage": 0.0,
                    "excused": False,
                },
                {
                    "viewer_id": "viewer-3",
                    "name": "Player 3",
                    "weekly_gain": 0,
                    "quota_percentage": 0.0,
                    "excused": True,
                },
            ],
            "top_3": [
                {
                    "viewer_id": "viewer-1",
                    "name": "Player 1",
                    "fans": 150,
                }
            ],
        }
        before = self.balances()
        first = process_weekly_report_economy(
            report_id="2026-07-week3",
            report=report,
        )
        after = self.balances()
        self.assertFalse(first["skipped"])
        self.assertGreater(after[1], before[1])
        self.assertLess(after[2], before[2])
        self.assertEqual(after[3], before[3])
        second = process_weekly_report_economy(
            report_id="2026-07-week3",
            report=report,
        )
        self.assertTrue(second["skipped"])
        self.assertEqual(self.balances(), after)

    def test_monthly_awards_use_current_club_identity(self):
        report = {
            "month": "2026-06",
            "created_at": "2026-07-24T00:00:00+00:00",
            "club_rank": 300,
            "club_tier": "A+",
            "economy_members": [
                {"viewer_id": "viewer-1", "name": "Player 1"},
            ],
            "awards": {
                "MVP": {"winner": "viewer-1"},
                "FMVP": "viewer-1",
            },
        }
        summary = process_monthly_report_economy(
            month_key="2026-06",
            report=report,
        )
        self.assertFalse(summary["skipped"])
        self.assertEqual(summary["unlinked_players_skipped"], 0)
        self.assertGreater(summary["total_carats_distributed"], 0)

    def test_report_generation_time_cannot_unlock_prelaunch_rewards(self):
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE game_metadata
                SET value = '2026-07-15T11:17:27.725115+00:00'
                WHERE key = 'economy_launch_timestamp'
                """
            )
        report = {
            "month": "2026-06",
            "created_at": "2030-01-01T00:00:00+00:00",
            "club_rank": 300,
            "club_tier": "A+",
            "economy_members": [
                {"viewer_id": "viewer-1", "name": "Player 1"},
            ],
            "awards": {},
        }
        before = self.balances()
        summary = process_monthly_report_economy(
            month_key="2026-06",
            report=report,
        )
        self.assertTrue(summary["skipped"])
        self.assertEqual(self.balances(), before)

    def test_monthly_awards_require_historical_month_membership(self):
        report = {
            "month": "2026-06",
            "club_rank": 300,
            "club_tier": "A+",
            "economy_members": [
                {"viewer_id": "viewer-1", "name": "Player 1"},
            ],
            "awards": {
                "MVP": {"winner": "viewer-2"},
                "FMVP": "viewer-2",
            },
        }
        before = self.balances()
        summary = process_monthly_report_economy(
            month_key="2026-06",
            report=report,
        )
        after = self.balances()
        self.assertEqual(summary["ineligible_awards_skipped"], 2)
        self.assertEqual(after[2], before[2])
        self.assertEqual(
            after[1],
            before[1] + 5400,
        )

    def test_monthly_snapshot_uses_that_month_not_the_current_roster(self):
        report = generate_monthly_report(
            "2026-06",
            {"2026-06": {}},
            {},
            {
                "viewer-current": {
                    "name": "Current Player",
                    "status": "veteran",
                }
            },
            {},
            {"2026-06": {"rank": 300}},
            {
                "members": [
                    {
                        "viewer_id": "viewer-historical",
                        "trainer_name": "Historical Player",
                    }
                ]
            },
        )
        self.assertEqual(
            report["economy_members"],
            [
                {
                    "viewer_id": "viewer-historical",
                    "name": "Historical Player",
                }
            ],
        )

    def test_weekly_snapshot_uses_the_completed_week_excuse_status(self):
        report = generate_weekly_report(
            "2026-07",
            "week3",
            {
                "2026-07": {
                    "week3": {
                        "viewer-1": {
                            "name": "Player 1",
                            "fans": 0,
                            "status": "EXCUSED",
                        },
                        "viewer-2": {
                            "name": "Player 2",
                            "fans": 0,
                            "status": "STRIKE",
                        },
                    }
                }
            },
            {},
            {
                "viewer-1": {"excused": False},
                "viewer-2": {"excused": True},
            },
            {},
            {"2026-07": {"rank": 300}},
            100,
        )
        excused = {
            member["viewer_id"]: member["excused"]
            for member in report["economy_members"]
        }
        self.assertEqual(
            excused,
            {
                "viewer-1": True,
                "viewer-2": False,
            },
        )

    def test_reward_period_boundaries_use_the_club_rollover(self):
        self.assertEqual(
            weekly_period_completed_at("2026-07", "week2").isoformat(),
            "2026-07-15T15:00:00+00:00",
        )
        self.assertEqual(
            monthly_period_completed_at("2026-07").isoformat(),
            "2026-08-01T15:00:00+00:00",
        )
        self.assertEqual(MONTHLY_PODIUM_REWARDS["third"], 3200)

    def test_audited_negative_balance_can_be_earned_back_but_not_spent(self):
        with database.database_connection() as connection:
            connection.execute("UPDATE players SET carats = -100 WHERE user_id = 1")
        add_carats(1, 40, "Debt recovery test")
        self.assertEqual(self.balances()[1], -60)
        with self.assertRaises(InsufficientCaratsError):
            spend_carats(1, 1, "Blocked debt spending test")

    def test_weekly_penalty_does_not_increase_a_negative_balance(self):
        with database.database_connection() as connection:
            connection.execute("UPDATE players SET carats = -100 WHERE user_id = 1")
        report = {
            "month": "2026-07",
            "week": "week3",
            "economy_members": [
                {
                    "viewer_id": "viewer-1",
                    "name": "Player 1",
                    "weekly_gain": 0,
                    "quota_percentage": 0.0,
                    "excused": False,
                }
            ],
            "top_3": [],
        }
        summary = process_weekly_report_economy(
            report_id="2026-07-week3",
            report=report,
        )
        self.assertFalse(summary["skipped"])
        self.assertEqual(self.balances()[1], -100)

    def test_invalid_reward_repair_is_auditable_and_idempotent(self):
        now = datetime.now(timezone.utc).isoformat()
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE game_metadata
                SET value = '2026-07-15T11:17:27.725115+00:00'
                WHERE key = 'economy_launch_timestamp'
                """
            )
            connection.execute("UPDATE players SET carats = 14500 WHERE user_id = 1")
            connection.execute(
                """
                INSERT INTO carat_transactions (
                    user_id,
                    amount,
                    balance_before,
                    balance_after,
                    reason,
                    reference_type,
                    reference_id,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    4500,
                    10000,
                    14500,
                    "Bad historical reward",
                    "monthly_club_tier",
                    "monthly:2026-06:club-tier:viewer-viewer-1",
                    now,
                ),
            )
        first = repair_invalid_reward_transactions(
            project_root=self.temporary_directory.name
        )
        second = repair_invalid_reward_transactions(
            project_root=self.temporary_directory.name
        )
        self.assertEqual(first["corrected_transactions"], 1)
        self.assertEqual(second["corrected_transactions"], 0)
        self.assertEqual(self.balances()[1], 10000)
        with database.database_connection() as connection:
            correction = connection.execute(
                "SELECT * FROM reward_corrections"
            ).fetchone()
        self.assertIsNotNone(correction)

    def test_active_race_refund_is_immediate_and_idempotent(self):
        now = datetime.now(timezone.utc).isoformat()
        with database.database_connection() as connection:
            connection.execute(
                "UPDATE players SET carats = 9500 WHERE user_id IN (1, 2)"
            )
            cursor = connection.execute(
                """
                INSERT INTO races (
                    player_one_id,
                    player_two_id,
                    wager,
                    status,
                    started_at
                )
                VALUES (1, 2, 500, 'active', ?)
                """,
                (now,),
            )
            race_id = int(cursor.lastrowid)
        self.assertTrue(cancel_active_race(race_id))
        self.assertFalse(cancel_active_race(race_id))
        self.assertEqual(
            {user_id: self.balances()[user_id] for user_id in (1, 2)},
            {1: 10000, 2: 10000},
        )
        with database.database_connection() as connection:
            refunds = connection.execute(
                """
                SELECT COUNT(*) AS total
                FROM carat_transactions
                WHERE
                    reference_type = 'race_wager_refund'
                    AND reference_id = ?
                """,
                (str(race_id),),
            ).fetchone()
        self.assertEqual(int(refunds["total"]), 2)

    def test_pal_allocation_is_a_maximum_and_growth_rates_apply(self):
        now = datetime.now(timezone.utc).isoformat()
        with database.database_connection() as connection:
            connection.execute(
                "INSERT INTO support_inventory (user_id,support_id,copies_owned,crystal_uncaps_used,"
                "first_obtained_at,updated_at) VALUES (1,12345,5,0,?,?)",
                (now, now),
            )
            connection.execute(
                "INSERT INTO support_decks (user_id,team_slot,deck_slot,support_id,limit_break,"
                "updated_at) VALUES (1,1,1,12345,4,?)",
                (now,),
            )
        with mock.patch(
            "Game.pal_allocations.get_pal_pool",
            return_value=100,
        ):
            allocation = set_pal_allocation(
                1,
                1,
                1,
                12345,
                {"speed": 40, "wit": 10},
            )
            self.assertEqual(sum(allocation.values()), 50)
            with self.assertRaises(ValueError):
                set_pal_allocation(
                    1,
                    1,
                    1,
                    12345,
                    {"speed": 101},
                    )
        effect = calculate_support_effect(
            support_data={"rarity": 3, "type": "pal"},
            limit_break=4,
            trainee_stat_bonuses={
                "speed": 20,
                "stamina": 0,
                "power": 0,
                "guts": 0,
                "wit": 10,
            },
            support_id=None,
            pal_allocation={"speed": 100, "wit": 100},
        )
        self.assertEqual(effect["speed"], 120.0)
        self.assertAlmostEqual(effect["wit"], 110.0)


class RaidEngineRegressionTest(unittest.TestCase):
    def setUp(self):
        # UI-only tests must never depend on the live player database merely
        # to resolve a trainer display name.
        self.trainer_name_patcher = mock.patch(
            "Game.raid_views.get_club_trainer_name",
            side_effect=lambda _user_id, fallback_name: fallback_name,
        )
        self.trainer_name_patcher.start()

    def tearDown(self):
        self.trainer_name_patcher.stop()

    def test_approved_race_pacing_and_push_margin_configuration(self):
        self.assertEqual(SPEED_ROLL_MINIMUM_MULTIPLIER, 0.85)
        self.assertEqual(SPEED_ROLL_MAXIMUM_MULTIPLIER, 1.00)
        self.assertEqual(PUSH_CLEAR_MARGIN_RATIO, 1.15)
        self.assertEqual(PUSH_DOMINANT_MARGIN_RATIO, 1.35)
        self.assertEqual(PUSH_OVERWHELMING_MARGIN_RATIO, 1.60)
        self.assertEqual(PUSH_MARGIN_STAT_INFLUENCE_EXPONENT, 0.20)
        self.assertEqual(PUSH_MARGIN_INTENSITY_ALPHA, 0.70)
        self.assertEqual(PUSH_MARGIN_INTENSITY_BETA, 1.70)
        self.assertEqual(PUSH_MARGIN_INTENSITY_SCALE, 0.77)

    def test_push_margin_formula_has_balanced_equal_stats_and_underdog_tail(self):
        def distribution(winner_stat, loser_stat):
            random.seed(20260906)
            results = [
                roll_push_margin(winner_stat, loser_stat)["severity"]
                for _ in range(20_000)
            ]
            return {
                severity: results.count(severity) / len(results)
                for severity in ("narrow", "clear", "dominant", "overwhelming")
            }

        equal = distribution(1200, 1200)
        self.assertGreaterEqual(equal["narrow"], 0.40)
        self.assertLessEqual(equal["narrow"], 0.50)
        self.assertGreaterEqual(equal["clear"], 0.20)
        self.assertLessEqual(equal["clear"], 0.30)
        self.assertGreaterEqual(equal["overwhelming"], 0.03)
        self.assertLessEqual(equal["overwhelming"], 0.05)

        underdog = distribution(1200, 1800)
        self.assertLessEqual(underdog["narrow"], 0.70)
        self.assertGreater(underdog["overwhelming"], 0.0)
        self.assertLess(underdog["overwhelming"], 0.01)

    def test_race_result_margin_scale_uses_24_meters_per_length(self):
        self.assertEqual(_margin_text(24.0), "1")
        self.assertEqual(_margin_text(240.0), "10")
        self.assertEqual(_margin_text(240.1), "DST")

    def test_daily_legend_view_refresh_handles_zero_equipped_uniques(self):
        """A normal Legend start must not retain the old singular button field."""
        player = make_racer(team=1, slot=1, name="Player", owner=1)
        legend = make_racer(team=2, slot=1, name="Legend", owner=-1)
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2000,
                bonus_stats=[],
            ),
            teams={1: [player], 2: [legend]},
        )
        session = SimpleNamespace(
            owner=SimpleNamespace(id=1),
            state=state,
        )

        view = DailyLegendRaceView(session)
        try:
            self.assertEqual(view.unique_buttons, [])
            self.assertFalse(view.run.disabled)
        finally:
            view.stop()

    def test_obey_configuration_and_tier_five_activation(self):
        boss = load_bosses()["obey_your_master"]
        self.assertEqual(
            boss["stats"],
            {
                "speed": 1200,
                "stamina": 900,
                "power": 1200,
                "guts": 1650,
                "wit": 2100,
            },
        )
        self.assertEqual(boss["aptitudes"]["medium"], "A")
        self.assertEqual(
            boss["unique_skill"]["name"],
            "All In on Japan's Stage",
        )
        players = [
            make_racer(
                team=1,
                slot=slot,
                name=f"Player {slot}",
                owner=slot,
                position=1100.0,
            )
            for slot in (1, 2, 3)
        ]
        obey = make_racer(
            team=2,
            slot=1,
            name="Obey Your Master",
            owner=-1,
            position=1200.0,
        )
        obey._boss_unique_skill_id = "all_in_on_japans_stage"
        inactive = [
            make_racer(
                team=2,
                slot=slot,
                name="Inactive",
                owner=-1,
                finished=True,
            )
            for slot in (2, 3)
        ]
        for uma in inactive:
            uma._results_excluded = True
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2400,
                bonus_stats=[],
                race_name="Japan Cup [G1] {1988}",
            ),
            teams={1: players, 2: [obey, *inactive]},
        )
        activate_obey_passives(state)
        self.assertEqual(obey._obey_active_tier, 5)
        self.assertEqual(obey._obey_active_turns, 5)
        self.assertEqual(
            obey._obey_debuff_targets,
            {(1, 1), (1, 2), (1, 3)},
        )

    def test_obey_wit_modifiers_stack_additively(self):
        boss = make_racer(
            team=2,
            slot=1,
            name="Obey Your Master",
            owner=-1,
        )
        boss._boss_unique_skill_id = "all_in_on_japans_stage"
        boss._obey_active_tier = 5
        boss._obey_active_turns = 5
        players = [
            make_racer(
                team=1,
                slot=slot,
                name=f"Player {slot}",
                owner=slot,
            )
            for slot in (1, 2, 3)
        ]
        for player in players:
            player._held_unique_skill_id = "all_in_on_japans_stage_player"
            player._obey_active_tier = 4
            player._obey_active_turns = 4
            player._obey_debuff_targets = {(2, 1)}
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2400,
                bonus_stats=[],
                race_name="Japan Cup",
            ),
            teams={1: players, 2: [boss]},
        )
        with mock.patch("Game.race_engine.random.random", return_value=0.70):
            result = roll_action_success(
                90.0,
                state=state,
                uma=boss,
            )
        self.assertAlmostEqual(result["wit_failure_modifier"], -0.40)
        self.assertAlmostEqual(result["failure_chance"], 0.60)
        self.assertTrue(result["succeeded"])
        self.assertEqual(result["changed_by_unique"], "prevented_failure")

    def test_final_results_privately_finish_all_racers_without_changing_winner(self):
        teams = {
            team: [
                make_racer(
                    team=team,
                    slot=slot,
                    name=f"Uma {team}-{slot}",
                    owner=team,
                    position=900.0 - slot * 5,
                )
                for slot in (1, 2, 3)
            ]
            for team in (1, 2)
        }
        winner = teams[1][0]
        winner.display_name = "Oguri Cap (Original)"
        winner.position = 1100.0
        winner.finished = True
        winner.finish_turn = 1
        winner.finish_fraction = 0.5
        winner.finish_tiebreaker = 0.1
        for team, racers in teams.items():
            for uma in racers:
                uma._trainer_name = f"Trainer {team}"
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="sprint",
                distance_meters=1000,
                bonus_stats=[],
            ),
            teams=teams,
            turn_number=2,
            completed=True,
            winner_team=1,
            winner_owner_id=1,
            winning_uma_slot=1,
            winning_uma_name=winner.display_name,
            position_history={
                1: {
                    f"{uma.team_number}:{uma.team_slot}": {
                        "start": 700.0,
                        "end": float(uma.position),
                    }
                    for racers in teams.values()
                    for uma in racers
                }
            },
        )
        rows = complete_race_results(state)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["horse_name"], "Oguri Cap")
        self.assertEqual(rows[0]["ft"], "0:05.0")
        self.assertEqual(state.winner_team, 1)
        self.assertEqual(state.winning_uma_name, winner.display_name)
        results_header = format_race_results_header(state)
        results = format_race_results(state)
        self.assertIn("`FP  Horse Name", results_header)
        self.assertIn("Trainer 1", results)
        self.assertNotIn("FP  Horse Name", results)
        self.assertNotIn("\n\n", results)
        self.assertNotIn("```", results)

    def test_matikanetannhauser_has_rice_shower_history_rewrite(self):
        encounter = LEGEND_ENCOUNTERS[106201][1030]
        self.assertEqual(
            encounter["title"]["display_name"],
            "Blue Rose Beyond the Ordinary",
        )
        self.assertIn((106201, 1030), LEGEND_ENCOUNTER_RESULT_LINES)

    def test_bullet_shot_is_renamed_and_can_be_used_more_than_once(self):
        player = make_racer(
            team=1,
            slot=1,
            name="Player",
            owner=1,
            position=1600.0,
        )
        leader = make_racer(
            team=2,
            slot=1,
            name="Leader",
            owner=2,
            position=1700.0,
        )
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2000,
                bonus_stats=[],
            ),
            teams={1: [player], 2: [leader]},
        )
        player._held_unique_skill_id = "bullet_shot_player"
        player._held_unique_skill_used = True
        self.assertEqual(get_unique_skill("bullet_shot").name, "Bullet Shot!")
        self.assertEqual(get_unique_skill("bullet_shot_player").name, "Bullet Shot!")
        self.assertFalse(get_unique_skill("bullet_shot").one_time_use)
        self.assertFalse(get_unique_skill("bullet_shot_player").one_time_use)
        self.assertTrue(player_legend_unique_skill_available(state))
        self.assertTrue(player_unique_skill_available(state, 1))

        boss = make_racer(
            team=2,
            slot=1,
            name="Dicta Striker",
            owner=-1,
            position=1600.0,
        )
        boss._raid_skill_used = True
        boss_state = RaceState(
            conditions=state.conditions,
            teams={1: [leader], 2: [boss]},
        )
        self.assertEqual(
            choose_boss_action(
                boss_state,
                {
                    "unique_skill": {"skill_id": "bullet_shot"},
                    "ai_profile": {},
                },
            )["action_type"],
            "unique",
        )

    def test_haiseiko_configuration_matches_the_approved_design(self):
        haiseiko = load_bosses()["haiseiko"]
        self.assertEqual(haiseiko["race"]["name"], "Takarazuka Kinen [OP] {1974}")
        self.assertEqual(haiseiko["race"]["distance_meters"], 2200)
        self.assertEqual(
            haiseiko["stats"],
            {
                "speed": 1350,
                "stamina": 1350,
                "power": 1650,
                "guts": 2100,
                "wit": 1350,
            },
        )
        self.assertEqual(
            haiseiko["aptitudes"],
            {
                "turf": "A",
                "dirt": "B",
                "sprint": "C",
                "mile": "A",
                "medium": "A",
                "long": "C",
            },
        )
        self.assertEqual(
            haiseiko["clear_title"]["display_name"],
            "The Monster of Local Racing",
        )
        self.assertEqual(
            haiseiko["unique_skill"]["name"],
            "Little Miss ♪ Monster ☆",
        )

    def test_monthly_world_boss_configurations_match_the_final_design(self):
        bosses = load_world_bosses()
        self.assertEqual(set(bosses), {"tokino_minoru", "secretariat", "eclipse"})
        self.assertTrue(all(raid_party_size(boss) == 5 for boss in bosses.values()))
        self.assertEqual(
            bosses["tokino_minoru"]["stats"],
            {
                "speed": 1500,
                "stamina": 1500,
                "power": 1500,
                "guts": 1500,
                "wit": 2400,
            },
        )
        self.assertEqual(
            bosses["secretariat"]["stats"],
            {
                "speed": 2100,
                "stamina": 2100,
                "power": 2100,
                "guts": 2100,
                "wit": 2100,
            },
        )
        self.assertEqual(bosses["eclipse"]["stats"]["stamina"], 3600)
        self.assertEqual(
            bosses["secretariat"]["unique_skill"]["name"],
            "Tremendous Machine",
        )
        self.assertEqual(
            bosses["secretariat"]["clear_title"],
            {
                "key": "32_l_margin",
                "display_name": "32 L Margin",
                "image_filename": "32 L Margin.png",
                "unlock_requirement": (
                    "Defeat Secretariat in the 1973 Belmont Stakes "
                    "Monthly World Boss."
                ),
            },
        )
        self.assertEqual(
            bosses["tokino_minoru"]["display_name"],
            "Tokino Minoru..?",
        )
        self.assertEqual(
            bosses["tokino_minoru"]["unique_skill"]["name"],
            "A Perfect Victory!",
        )
        self.assertEqual(
            bosses["tokino_minoru"]["rewards"]["held_item_key"],
            A_PERFECT_VICTORY_ITEM_KEY,
        )
        self.assertEqual(
            bosses["secretariat"]["rewards"]["held_item_key"],
            TREMENDOUS_MACHINE_ITEM_KEY,
        )
        self.assertEqual(
            bosses["eclipse"]["rewards"]["held_item_key"],
            THE_REST_NOWHERE_ITEM_KEY,
        )
        self.assertEqual(
            {
                key: HELD_ITEM_DEFINITIONS[key]["name"]
                for key in (
                    A_PERFECT_VICTORY_ITEM_KEY,
                    TREMENDOUS_MACHINE_ITEM_KEY,
                    THE_REST_NOWHERE_ITEM_KEY,
                )
            },
            {
                "a_perfect_victory": "A Perfect Victory!",
                "tremendous_machine": "Tremendous Machine",
                "the_rest_nowhere": "The Rest Nowhere",
            },
        )
        self.assertEqual(
            len(
                {
                    boss["visual_theme"]["color"]
                    for boss in bosses.values()
                }
            ),
            3,
        )
        self.assertTrue(
            all(
                set(boss["visual_theme"]) == {"color"}
                for boss in bosses.values()
            )
        )

    def test_racetracks_are_configured_and_obey_tier_four_requires_tokyo(self):
        for _ in range(50):
            conditions = generate_race_conditions()
            self.assertIn(conditions.venue, RACETRACK_SURFACES)
            self.assertIn(
                conditions.surface,
                RACETRACK_SURFACES[conditions.venue],
            )

        with Path("Legend Data/daily_legends.json").open(
            encoding="utf-8"
        ) as file:
            legends = json.load(file)["legends"]
        self.assertTrue(
            all(legend.get("venue") for legend in legends if legend["enabled"])
        )
        self.assertTrue(
            all(
                boss["race"].get("venue")
                for boss in load_bosses().values()
            )
        )

        holder = make_racer(
            team=1,
            slot=1,
            name="Holder",
            owner=1,
        )
        definition = get_unique_skill("all_in_on_japans_stage_player")
        tokyo = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2400,
                bonus_stats=[],
                venue="Tokyo",
            ),
            teams={1: [holder], 2: []},
        )
        kyoto = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2400,
                bonus_stats=[],
                venue="Kyoto",
            ),
            teams={1: [holder], 2: []},
        )
        self.assertEqual(_obey_tier_for_race(tokyo, holder, definition), 4)
        self.assertEqual(_obey_tier_for_race(kyoto, holder, definition), 3)

    def test_tremendous_machine_splits_movement_at_one_percent_boundaries(self):
        distance = _progressive_power_distance(
            position=9.5,
            race_distance=1000.0,
            base_rate=0.0,
            power_rate=100.0,
            step=0.01,
        )
        self.assertAlmostEqual(distance, 1.5)
        player_distance = _progressive_power_distance(
            position=9.5,
            race_distance=1000.0,
            base_rate=0.0,
            power_rate=100.0,
            step=0.005,
        )
        self.assertAlmostEqual(player_distance, 0.5)

    def test_tokino_vision_reveals_tazuna_without_narrator_dialogue(self):
        tokino = load_world_bosses()["tokino_minoru"]
        player = make_racer(
            team=1,
            slot=1,
            name="Player",
            owner=1,
        )
        boss = make_racer(
            team=2,
            slot=1,
            name=tokino["display_name"],
            owner=-1,
        )
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2400,
                bonus_stats=[],
            ),
            teams={1: [player], 2: [boss]},
        )
        lobby = SimpleNamespace(
            id="tokino-reveal-test",
            boss=tokino,
            members=[
                {
                    "user_id": 1,
                    "user": SimpleNamespace(display_name="Trainer"),
                }
            ],
        )
        session = RaidRaceSession(lobby, state)
        self.assertEqual(boss.display_name, "Tokino Minoru..?")
        self.assertTrue(session.reveal_boss_identity())
        self.assertEqual(boss.display_name, "Tazuna Hayakawa")
        self.assertEqual(
            lobby.boss["artwork"],
            "Tazuna Hayakawa Revealed.png",
        )

        dialogue = raid_result_dialogue(tokino, True)
        self.assertEqual(dialogue[0][0], "Tazuna Hayakawa")
        self.assertIn("Director Akikawa", {speaker for speaker, _ in dialogue})
        self.assertNotIn("Narrator", {speaker for speaker, _ in dialogue})

    def test_tremendous_machine_emits_one_timed_message_per_crossed_zone(self):
        runner = make_racer(
            team=1,
            slot=1,
            name="Runner",
            owner=1,
            position=0.0,
        )
        rival = make_racer(
            team=2,
            slot=1,
            name="Rival",
            owner=2,
            position=0.0,
        )
        runner._held_unique_skill_id = "tremendous_machine_player"
        runner._using_run_replacement = True
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="mile",
                distance_meters=1000,
                bonus_stats=[],
            ),
            teams={1: [runner], 2: [rival]},
        )
        action_check = {
            "succeeded": True,
            "failure_chance": 0.0,
            "success_chance": 1.0,
            "roll": 1.0,
        }
        with mock.patch("Game.race_engine.random.uniform", return_value=1.0):
            perform_run(state, runner, action_check=action_check)
        messages = [
            presentation
            for presentation in state.skill_presentations
            if presentation.get("rapid")
            and "Tremendous Machine" in presentation.get("title", "")
        ]
        expected_zones = min(100, int(runner.position / 10.0 + 1e-9))
        self.assertEqual(len(messages), expected_zones)
        self.assertTrue(all(message["delay"] < 0.5 for message in messages))

    def test_rest_nowhere_logs_marks_and_escape(self):
        eclipse = make_racer(
            team=2,
            slot=1,
            name="Eclipse",
            owner=-1,
            position=500.0,
        )
        challenger = make_racer(
            team=1,
            slot=1,
            name="Challenger",
            owner=1,
            position=200.0,
        )
        eclipse._boss_unique_skill_id = "the_rest_nowhere"
        eclipse._rest_nowhere_active = True
        eclipse._rest_nowhere_marks = set()
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="long",
                distance_meters=6400,
                bonus_stats=[],
            ),
            teams={1: [challenger], 2: [eclipse]},
        )
        _update_rest_nowhere_marks(state, eclipse)
        self.assertTrue(
            any(
                "was marked Nowhere" in event["message"]
                for event in state.event_log
            )
        )
        self.assertTrue(
            any(
                presentation.get("rapid")
                for presentation in state.skill_presentations
            )
        )
        challenger.position = 600.0
        _update_rest_nowhere_marks(state, eclipse)
        self.assertTrue(
            any(
                "escaped Nowhere" in event["message"]
                for event in state.event_log
            )
        )

    def test_eclipse_marks_end_inside_220m_and_debuff_only_boss_marks(self):
        eclipse = make_racer(
            team=2,
            slot=1,
            name="Eclipse",
            owner=-1,
            position=500.0,
        )
        challenger = make_racer(
            team=1,
            slot=1,
            name="Challenger",
            owner=1,
            position=200.0,
        )
        eclipse._boss_unique_skill_id = "the_rest_nowhere"
        eclipse._rest_nowhere_active = True
        eclipse._rest_nowhere_marks = set()
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="long",
                distance_meters=6400,
                bonus_stats=[],
            ),
            teams={1: [challenger], 2: [eclipse]},
        )

        base_speed = float(challenger.race_stats["speed"])
        challenger.stamina_remaining = 1000.0
        challenger.stamina_maximum = 1000.0
        _update_rest_nowhere_marks(state, eclipse)
        self.assertIn((1, 1), eclipse._rest_nowhere_marks)
        self.assertAlmostEqual(
            get_temporary_speed(challenger, state),
            (base_speed * 0.95) + challenger.race_stats["guts"] / 6.0,
        )
        self.assertAlmostEqual(spend_stamina(challenger, 100.0), 105.0)

        challenger.position = 280.0
        _update_rest_nowhere_marks(state, eclipse)
        self.assertNotIn((1, 1), eclipse._rest_nowhere_marks)
        self.assertFalse(challenger._rest_nowhere_boss_sources)
        self.assertAlmostEqual(spend_stamina(challenger, 100.0), 100.0)

        item_holder = make_racer(
            team=2,
            slot=1,
            name="Item Holder",
            owner=2,
            position=500.0,
        )
        challenger.position = 200.0
        challenger.stamina_remaining = 1000.0
        item_holder._held_unique_skill_id = "the_rest_nowhere_player"
        item_holder._rest_nowhere_active = True
        item_holder._rest_nowhere_marks = set()
        item_state = RaceState(
            conditions=state.conditions,
            teams={1: [challenger], 2: [item_holder]},
        )
        _update_rest_nowhere_marks(item_state, item_holder)
        self.assertIn((1, 1), item_holder._rest_nowhere_marks)
        self.assertFalse(challenger._rest_nowhere_boss_sources)
        self.assertAlmostEqual(spend_stamina(challenger, 100.0), 100.0)

    def test_rest_nowhere_early_power_works_on_two_eligible_turns(self):
        challenger = make_racer(
            team=1,
            slot=1,
            name="Challenger",
            owner=1,
            position=200.0,
        )
        eclipse = make_racer(
            team=2,
            slot=1,
            name="Eclipse",
            owner=-1,
            position=100.0,
        )
        challenger.race_stats["wit"] = 5000.0
        eclipse.race_stats.update(
            power=1800.0,
            wit=5000.0,
        )
        challenger.stamina_maximum = 5000.0
        challenger.stamina_remaining = 5000.0
        eclipse.stamina_maximum = 5000.0
        eclipse.stamina_remaining = 5000.0
        eclipse._boss_unique_skill_id = "the_rest_nowhere"
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="long",
                distance_meters=10000,
                bonus_stats=[],
            ),
            teams={1: [challenger], 2: [eclipse]},
        )

        early_power_messages = []
        successful_check = {
            "succeeded": True,
            "roll": 1.0,
            "failure_chance": 0.0,
            "success_chance": 1.0,
        }
        for _ in range(3):
            challenger._forced_run_check = dict(successful_check)
            eclipse._forced_run_check = dict(successful_check)
            with mock.patch(
                "Game.race_engine.random.uniform",
                return_value=1.0,
            ):
                resolve_turn(
                    state,
                    {1: {"action_type": "run"}},
                    {1: {"action_type": "run"}},
                )
            early_power_messages.extend(
                event["message"]
                for event in state.event_log
                if "added 40% of Power to Speed" in event["message"]
            )
            challenger.position = eclipse.position + 100.0

        self.assertEqual(
            eclipse._rest_nowhere_early_power_uses,
            2,
        )
        self.assertEqual(len(early_power_messages), 2)
        self.assertIn("(1/2)", early_power_messages[0])
        self.assertIn("(2/2)", early_power_messages[1])

    def test_raid_practice_fills_every_daily_legend_action(self):
        player = make_racer(
            team=1,
            slot=1,
            name="Player",
            owner=1,
        )
        legends = [
            make_racer(
                team=1,
                slot=slot,
                name=f"Legend {slot}",
                owner=-slot,
            )
            for slot in range(2, 6)
        ]
        for legend in legends:
            legend._raid_practice_legend = True

        boss = make_racer(
            team=2,
            slot=1,
            name="World Boss",
            owner=-100,
        )
        inactive = [
            make_racer(
                team=2,
                slot=slot,
                name="Inactive",
                owner=-100 - slot,
                finished=True,
            )
            for slot in range(2, 6)
        ]
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="long",
                distance_meters=10000,
                bonus_stats=[],
            ),
            teams={
                1: [player, *legends],
                2: [boss, *inactive],
            },
        )
        lobby = SimpleNamespace(
            id="practice-action-test",
            boss={"race": {"name": "Practice"}},
            members=[
                {
                    "user_id": 1,
                    "user": SimpleNamespace(display_name="Trainer"),
                }
            ],
        )
        session = RaidRaceSession(
            lobby,
            state,
            practice_mode=True,
        )
        session.actions = {1: {"action_type": "run"}}
        session.add_practice_legend_actions()
        self.assertEqual(set(session.actions), {1, 2, 3, 4, 5})

        with mock.patch(
            "Game.raid_bosses.choose_boss_action",
            return_value={"action_type": "run"},
        ):
            result = resolve_raid_turn(
                state,
                {"unique_skill": {}, "ai_profile": {}},
                {1: {"action_type": "run"}},
            )
        self.assertIs(result["state"], state)
        self.assertEqual(state.turn_number, 2)

    def test_raid_trainee_selector_is_private_and_owner_only(self):
        owner = SimpleNamespace(id=30)
        lobby = SimpleNamespace(
            information_only=False,
            members=[
                {
                    "user_id": owner.id,
                    "user": owner,
                    "team_slot": None,
                }
            ],
        )
        response = SimpleNamespace(
            defer=mock.AsyncMock(),
            send_message=mock.AsyncMock(),
        )
        interaction = SimpleNamespace(
            user=owner,
            response=response,
            edit_original_response=mock.AsyncMock(),
        )
        calculated = {
            "display_name": "Oguri Cap (Original)",
        }

        async def exercise_selector():
            with (
                mock.patch(
                    "Game.raid_views.calculate_uma_stats",
                    return_value=calculated,
                ),
                mock.patch(
                    "Game.raid_views.deck_is_complete",
                    return_value=True,
                ),
            ):
                lobby_view = RaidLobbyView(lobby)
                await lobby_view.choose.callback(interaction)

                trainee_view = RaidTraineeView(lobby, owner.id)
                stranger = SimpleNamespace(
                    user=SimpleNamespace(id=99),
                    response=SimpleNamespace(
                        send_message=mock.AsyncMock(),
                    ),
                )
                allowed = await trainee_view.interaction_check(stranger)
                return stranger, allowed

        stranger, allowed = asyncio.run(exercise_selector())
        response.defer.assert_awaited_once_with(
            ephemeral=True,
            thinking=True,
        )
        interaction.edit_original_response.assert_awaited_once()
        self.assertFalse(allowed)
        stranger.response.send_message.assert_awaited_once_with(
            "❌ This trainee selector belongs to another trainer.",
            ephemeral=True,
        )

    def test_secretariat_narrator_calls_are_conditional_and_one_time(self):
        boss = make_racer(
            team=2,
            slot=1,
            name="Secretariat",
            owner=-1,
            position=1100.0,
        )
        challenger = make_racer(
            team=1,
            slot=1,
            name="Challenger",
            owner=1,
            position=300.0,
        )
        boss._run_replacement_presented = True
        state = RaceState(
            conditions=RaceConditions(
                surface="dirt",
                distance_category="long",
                distance_meters=2400,
                bonus_stats=[],
            ),
            teams={1: [challenger], 2: [boss]},
        )
        secretariat = load_world_bosses()["secretariat"]
        _add_world_boss_narration(state, secretariat)
        _add_world_boss_narration(state, secretariat)
        thirty_one_calls = [
            event
            for event in state.event_log
            if "thirty-one lengths" in event["message"]
        ]
        self.assertEqual(len(thirty_one_calls), 1)

    def test_race_engine_accepts_a_five_trainer_world_boss_party(self):
        players = [
            make_racer(
                team=1,
                slot=slot,
                name=f"Player {slot}",
                owner=slot,
            )
            for slot in range(1, 6)
        ]
        boss = make_racer(
            team=2,
            slot=1,
            name="World Boss",
            owner=-1,
        )
        dummies = [
            make_racer(
                team=2,
                slot=slot,
                name="Inactive",
                owner=-1,
                finished=True,
            )
            for slot in range(2, 6)
        ]
        for dummy in dummies:
            dummy._results_excluded = True
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2400,
                bonus_stats=[],
            ),
            teams={1: players, 2: [boss, *dummies]},
        )
        resolve_turn(
            state,
            {slot: {"action_type": "run"} for slot in range(1, 6)},
            {
                1: {"action_type": "run"},
                **{
                    slot: {"action_type": "finished"}
                    for slot in range(2, 6)
                },
            },
        )
        self.assertEqual(state.turn_number, 2)

    def test_little_miss_monster_duel_window_does_not_stack(self):
        boss = make_racer(
            team=2,
            slot=1,
            name="Haiseiko",
            owner=-1,
            position=1500.0,
        )
        player = make_racer(
            team=1,
            slot=1,
            name="Player",
            owner=1,
            position=1680.0,
        )
        boss._boss_unique_skill_id = "little_miss_monster"
        player._held_unique_skill_id = "little_miss_monster_player"
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2200,
                bonus_stats=[],
            ),
            teams={1: [player], 2: [boss]},
        )
        window = get_duel_window(player, boss)
        self.assertEqual(window["range_meters"], 200.0)
        self.assertEqual(window["start_race_fraction"], 0.65)
        self.assertTrue(
            is_duel_eligible(
                state,
                player,
                boss,
                RaceAction("run"),
                RaceAction("run"),
            )
        )
        self.assertFalse(player_unique_skill_available(state, 1))
        self.assertFalse(player_legend_unique_skill_available(state))

    def test_little_miss_monster_counts_every_other_nearby_active_uma(self):
        carrier = make_racer(
            team=1,
            slot=1,
            name="Carrier",
            owner=1,
            position=1500.0,
        )
        teammate = make_racer(
            team=1,
            slot=2,
            name="Teammate",
            owner=1,
            position=1520.0,
        )
        opponent = make_racer(
            team=2,
            slot=1,
            name="Opponent",
            owner=2,
            position=1490.0,
        )
        distant = make_racer(
            team=2,
            slot=2,
            name="Distant",
            owner=2,
            position=1800.0,
        )
        carrier._held_unique_skill_id = "little_miss_monster_player"
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2200,
                bonus_stats=[],
            ),
            teams={1: [carrier, teammate], 2: [opponent, distant]},
        )
        original_power = carrier.race_stats["power"]
        original_guts = carrier.race_stats["guts"]
        boosts = {}
        activate_duel_passive(state, carrier, boosts)
        # The holder is excluded. One teammate and one opponent are included:
        # 1 + (2 × 20%) = 1.4.
        self.assertAlmostEqual(carrier.race_stats["power"], original_power * 1.4)
        self.assertAlmostEqual(carrier.race_stats["guts"], original_guts * 1.4)
        self.assertEqual(len(state.skill_presentations), 1)
        self.assertIn("2", state.skill_presentations[0]["description"])
        restore_duel_passives(boosts)
        self.assertAlmostEqual(carrier.race_stats["power"], original_power)
        self.assertAlmostEqual(carrier.race_stats["guts"], original_guts)

    def test_haiseiko_passive_is_presented_and_restored_after_a_raid_turn(self):
        players = [
            make_racer(
                team=1,
                slot=slot,
                name=f"Player {slot}",
                owner=slot,
                position=1500.0 + slot * 10,
            )
            for slot in range(1, 4)
        ]
        boss = make_racer(
            team=2,
            slot=1,
            name="Haiseiko",
            owner=-1,
            position=1500.0,
        )
        boss._boss_unique_skill_id = "little_miss_monster"
        dummies = [
            make_racer(
                team=2,
                slot=slot,
                name="Inactive",
                owner=-slot,
                position=0.0,
                finished=True,
            )
            for slot in (2, 3)
        ]
        for racer in players + [boss]:
            racer._forced_run_check = {
                "succeeded": True,
                "failure_chance": 0.0,
                "success_chance": 1.0,
                "roll": 1.0,
            }
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2200,
                bonus_stats=[],
            ),
            teams={1: players, 2: [boss, *dummies]},
        )
        original_power = boss.race_stats["power"]
        original_guts = boss.race_stats["guts"]
        result = resolve_raid_turn(
            state,
            load_bosses()["haiseiko"],
            {
                slot: {"action_type": "run"}
                for slot in range(1, 4)
            },
        )
        self.assertEqual(len(result["skill_presentations"]), 1)
        self.assertEqual(
            result["skill_presentations"][0]["skill_name"],
            "Little Miss ♪ Monster ☆",
        )
        self.assertIn("120%", result["skill_presentations"][0]["description"])
        self.assertAlmostEqual(boss.race_stats["power"], original_power)
        self.assertAlmostEqual(boss.race_stats["guts"], original_guts)

    def test_all_enabled_legends_have_normal_and_matchup_outcomes(self):
        legend_config = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "Legend Data"
                / "daily_legends.json"
            ).read_text(encoding="utf-8")
        )
        enabled_ids = {
            int(legend["card_id"])
            for legend in legend_config["legends"]
            if legend.get("enabled")
        }
        self.assertEqual(enabled_ids, set(LEGEND_LINES))
        self.assertEqual(enabled_ids, set(LEGEND_RESULT_LINES))

        configured_encounters = {
            (int(legend_id), int(character_id))
            for legend_id, encounters in LEGEND_ENCOUNTERS.items()
            for character_id in encounters
        }
        self.assertEqual(
            configured_encounters,
            set(LEGEND_ENCOUNTER_RESULT_LINES),
        )

        with mock.patch(
            "Game.race_dialogue.load_raw_trainee_cards",
            return_value={
                102501: {"char_id": 1025},
                111301: {"char_id": 1113},
            },
        ):
            cafe_vs_tachyon = legend_encounter(
                {"card_id": 103201},
                102501,
            )
            pandora_vs_kawakami = legend_encounter(
                {"card_id": 103901},
                111301,
            )
        self.assertEqual(
            cafe_vs_tachyon["title"]["display_name"],
            "The Failed Formula",
        )
        self.assertEqual(cafe_vs_tachyon["challenger_char_id"], 1025)
        self.assertEqual(
            pandora_vs_kawakami["title"]["display_name"],
            "The Princess in Pandora's Box",
        )
        self.assertEqual(
            LEGEND_ENCOUNTERS[102501][1094]["title"]["display_name"],
            "The Road Past the Cafe",
        )
        self.assertIn(
            (103201, 1025),
            LEGEND_ENCOUNTER_RESULT_LINES,
        )
        self.assertIn("I'll smash", LEGEND_LINES[103901])
        self.assertNotIn(
            "The princess",
            LEGEND_RESULT_LINES[103901]["legend_wins"],
        )

        smart_falcon = next(
            legend
            for legend in legend_config["legends"]
            if int(legend["card_id"]) == 104602
        )
        with mock.patch(
            "Game.race_result_dialogue.load_raw_trainee_cards",
            return_value={110001: {"char_id": 1100}},
        ):
            result = legend_result_dialogue(
                smart_falcon,
                110001,
                challenger_won=True,
            )
        self.assertEqual(result[0][0], "Smart Falcon")
        self.assertIn("encore", result[0][1].lower())

        encounter = {
            "outcomes": {
                "players_win": [("A", "Players won.")],
                "boss_wins": [("B", "Boss won.")],
            }
        }
        self.assertEqual(
            raid_result_dialogue({}, True, encounter),
            [("A", "Players won.")],
        )

    def test_biwa_hayahide_legends_use_requested_races_and_matchups(self):
        legend_config = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "Legend Data"
                / "daily_legends.json"
            ).read_text(encoding="utf-8")
        )
        legends = {
            int(legend["card_id"]): legend
            for legend in legend_config["legends"]
        }

        original = legends[102301]
        self.assertEqual(
            original["race_name"],
            "Tenno Sho (Spring) [G1] {1994}",
        )
        self.assertEqual(original["venue"], "Hanshin")
        self.assertEqual(original["distance_meters"], 3200)
        self.assertEqual(set(LEGEND_ENCOUNTERS[102301]), {1050, 1060, 1062})

        christmas = legends[102302]
        self.assertEqual(
            christmas["race_name"],
            "Kikuka Sho (Japanese St.Leger) [G1] {1993}",
        )
        self.assertEqual(christmas["venue"], "Kyoto")
        self.assertEqual(christmas["distance_meters"], 3000)
        self.assertEqual(set(LEGEND_ENCOUNTERS[102302]), {1035, 1050, 1103})

        for legend_id, character_ids in {
            102301: {1050, 1060, 1062},
            102302: {1035, 1050, 1103},
        }.items():
            for character_id in character_ids:
                self.assertIn(
                    (legend_id, character_id),
                    LEGEND_ENCOUNTER_RESULT_LINES,
                )

    def test_nice_nature_original_uses_1991_kokura_kinen_with_ikuno_dictus(self):
        legend_config = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "Legend Data"
                / "daily_legends.json"
            ).read_text(encoding="utf-8")
        )
        nice_nature_original = next(
            legend
            for legend in legend_config["legends"]
            if int(legend["card_id"]) == 106001
        )
        nice_nature_cheerleader = next(
            legend
            for legend in legend_config["legends"]
            if int(legend["card_id"]) == 106002
        )

        self.assertEqual(
            nice_nature_original["race_name"],
            "Kokura Kinen [G3] {1991}",
        )
        self.assertEqual(nice_nature_original["venue"], "Kokura")
        self.assertEqual(nice_nature_original["distance_meters"], 2000)
        self.assertEqual(set(LEGEND_ENCOUNTERS[106001]), {1063})
        self.assertIn((106001, 1063), LEGEND_ENCOUNTER_RESULT_LINES)
        self.assertEqual(
            LEGEND_ENCOUNTERS[106001][1063]["title"]["display_name"],
            "Iron Defies the Favorite",
        )
        self.assertEqual(
            nice_nature_cheerleader["race_name"],
            "Takamatsunomiya Hai [G2] {1994}",
        )
        self.assertEqual(nice_nature_cheerleader["venue"], "Chukyo")
        self.assertEqual(set(LEGEND_ENCOUNTERS[106002]), {1035})
        self.assertIn((106002, 1035), LEGEND_ENCOUNTER_RESULT_LINES)
        self.assertEqual(
            LEGEND_ENCOUNTERS[106002][1035]["title"]["display_name"],
            "The Summer Script Rewritten",
        )

    def test_super_creek_legends_use_requested_races_and_matchups(self):
        legend_config = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "Legend Data"
                / "daily_legends.json"
            ).read_text(encoding="utf-8")
        )
        legends = {
            int(legend["card_id"]): legend
            for legend in legend_config["legends"]
        }

        original = legends[104501]
        self.assertEqual(original["race_name"], "Tenno Sho (Spring) [G1] {1990}")
        self.assertEqual(original["venue"], "Kyoto")
        self.assertEqual(original["distance_meters"], 3200)
        self.assertEqual(set(LEGEND_ENCOUNTERS[104501]), {1034})
        self.assertEqual(
            LEGEND_ENCOUNTERS[104501][1034]["title"]["display_name"],
            "The One Against the Current",
        )
        self.assertIn((104501, 1034), LEGEND_ENCOUNTER_RESULT_LINES)

        halloween = legends[104502]
        self.assertEqual(
            halloween["race_name"],
            "Kikuka Sho (Japanese St.Leger) [G1] {1988}",
        )
        self.assertEqual(halloween["venue"], "Kyoto")
        self.assertEqual(halloween["distance_meters"], 3000)
        self.assertEqual(set(LEGEND_ENCOUNTERS[104502]), {1072})
        self.assertEqual(
            LEGEND_ENCOUNTERS[104502][1072]["title"]["display_name"],
            "The Blade Parts the Current",
        )
        self.assertIn((104502, 1072), LEGEND_ENCOUNTER_RESULT_LINES)

    def test_sell_all_returns_to_continue_selling_result_view(self):
        bot_path = (
            Path(__file__).resolve().parents[1]
            / "Discord Bot"
            / "bot.py"
        )
        tree = ast.parse(bot_path.read_text(encoding="utf-8"))
        sell_quantity_view = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "SellQuantityView"
        )
        sell_all = next(
            node
            for node in sell_quantity_view.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "sell_all"
        )
        successful_edit = next(
            node
            for node in reversed(sell_all.body)
            if isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Await)
        )
        self.assertIn("SellResultView", ast.unparse(successful_edit))

    def test_unequiptrainee_command_and_help_use_consistent_name(self):
        bot_path = (
            Path(__file__).resolve().parents[1]
            / "Discord Bot"
            / "bot.py"
        )
        source = bot_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        command_names = {
            node.name
            for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef)
            and any(
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "command"
                for decorator in node.decorator_list
            )
        }

        self.assertIn("unequiptrainee", command_names)
        self.assertNotIn("unequipuma", command_names)
        self.assertIn('"unequiptrainee": "!unequiptrainee <slot>"', source)
        self.assertNotIn("unequipuma", source.lower())

    def test_legends_and_raids_reject_incomplete_support_decks(self):
        calculated = {
            "trainee_card_id": 100101,
        }
        with (
            mock.patch(
                "Game.legend_races.calculate_uma_stats",
                return_value=calculated,
            ),
            mock.patch(
                "Game.legend_races.deck_is_complete",
                return_value=False,
            ),
        ):
            with self.assertRaisesRegex(ValueError, "all six support cards"):
                build_daily_legend_state(
                    1,
                    1,
                    {
                        "char_id": 1002,
                    },
                )
        conditions = RaceConditions(
            surface="turf",
            distance_category="medium",
            distance_meters=2000,
            bonus_stats=[],
        )
        with (
            mock.patch(
                "Game.raid_bosses.calculate_uma_stats",
                return_value=calculated,
            ),
            mock.patch(
                "Game.raid_bosses.deck_is_complete",
                return_value=False,
            ),
        ):
            with self.assertRaisesRegex(ValueError, "all six support cards"):
                build_player(1, 1, 1, conditions)

    def test_2400m_turf_travel_baseline_matches_current_tuning(self):
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2400,
                bonus_stats=[],
            ),
            teams={1: [], 2: []},
        )
        baseline = get_travel_stamina_cost_per_meter(state) * 2400
        self.assertAlmostEqual(baseline, 816.0)

    def test_power_contributes_on_the_turn_that_crosses_final_20_percent(self):
        racer = make_racer(
            team=1,
            slot=1,
            name="Runner",
            owner=1,
            position=1550,
        )
        racer.race_stats.update(
            speed=1200.0,
            power=900.0,
            guts=0.0,
            wit=1200.0,
            stamina=2000.0,
        )
        racer.stamina_maximum = 2000.0
        racer.stamina_remaining = 2000.0
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2000,
                bonus_stats=[],
            ),
            teams={1: [racer], 2: []},
        )
        with mock.patch("Game.race_engine.random.uniform", return_value=1.0):
            result = perform_run(
                state,
                racer,
                action_check={
                    "succeeded": True,
                    "roll": 1.0,
                    "failure_chance": 0.0,
                    "success_chance": 1.0,
                },
            )
        self.assertAlmostEqual(result["late_race_fraction"], 7 / 12)
        self.assertAlmostEqual(result["power_contribution"], 525.0)
        self.assertAlmostEqual(result["distance"], 172.5)

    def test_failed_run_moves_20_percent_and_failed_recover_restores_15_percent(self):
        racer = make_racer(
            team=1,
            slot=1,
            name="Runner",
            owner=1,
            position=0,
        )
        racer.race_stats.update(speed=800.0, power=0.0, guts=0.0)
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2000,
                bonus_stats=[],
            ),
            teams={1: [racer], 2: []},
        )
        failed_check = {
            "succeeded": False,
            "roll": 0.0,
            "failure_chance": 1.0,
            "success_chance": 0.0,
        }
        with mock.patch("Game.race_engine.random.uniform", return_value=1.0):
            run_result = perform_run(
                state,
                racer,
                action_check=failed_check,
            )
        self.assertFalse(run_result["succeeded"])
        self.assertAlmostEqual(run_result["distance"], 16.0)

        racer.stamina_maximum = 1000.0
        racer.stamina_remaining = 0.0
        with mock.patch(
            "Game.race_engine.roll_action_success",
            return_value=failed_check,
        ):
            recover_result = perform_recover(state, racer)
        self.assertFalse(recover_result["succeeded"])
        self.assertAlmostEqual(recover_result["recovered"], 150.0)

    def test_every_enabled_legend_has_dialogue_and_matchups_are_preconfigured(self):
        import json

        with Path("Legend Data/daily_legends.json").open(encoding="utf-8") as file:
            legends = [
                entry for entry in json.load(file)["legends"] if entry.get("enabled")
            ]
        self.assertEqual(
            {int(entry["card_id"]) for entry in legends},
            set(LEGEND_LINES),
        )
        oguri = next(entry for entry in legends if entry["card_id"] == 100602)
        with mock.patch(
            "Game.race_dialogue.load_raw_trainee_cards",
            return_value={102101: {"char_id": 1021}},
        ):
            encounter = legend_encounter(oguri, 102101)
        self.assertEqual(
            encounter["title"]["display_name"],
            "The Grand Prix Rewritten",
        )
        with mock.patch(
            "Game.race_dialogue.load_raw_trainee_cards",
            return_value={107001: {"char_id": 1070}},
        ):
            raid_dialogue = raid_encounter(
                {"boss_id": "dicta_striker"},
                [107001],
            )
        self.assertIsNotNone(raid_dialogue)
        self.assertIn("Sirius Symboli", raid_dialogue["dialogue"][0][0])

    def test_private_project_config_can_be_supplied_by_environment(self):
        with mock.patch.dict(
            "os.environ",
            {
                "UMA_MOE_API_KEY": "test-key",
                "UMA_MOE_CIRCLE_ID": "123",
                "UMACLUB_PASS_QUOTA": "456",
                "UMACLUB_WARNING_QUOTA": "321",
            },
            clear=False,
        ):
            config = require_project_config(
                "api_key",
                "circle_id",
                "pass_quota",
                "warning_quota",
            )
        self.assertEqual(config["api_key"], "test-key")
        self.assertEqual(config["circle_id"], 123)
        self.assertEqual(config["pass_quota"], 456)
        self.assertEqual(config["warning_quota"], 321)

    def test_raid_boss_is_a_valid_nearby_push_target(self):
        allies = [
            make_racer(team=1, slot=slot, name=f"Ally {slot}", owner=slot)
            for slot in (1, 2, 3)
        ]
        boss = make_racer(
            team=2,
            slot=1,
            name="Dicta Striker",
            owner=-1,
        )
        inactive_two = make_racer(
            team=2,
            slot=2,
            name="Inactive",
            owner=-1,
            finished=True,
        )
        inactive_three = make_racer(
            team=2,
            slot=3,
            name="Inactive",
            owner=-1,
            finished=True,
        )
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2000,
                bonus_stats=[],
            ),
            teams={
                1: allies,
                2: [boss, inactive_two, inactive_three],
            },
            turn_number=2,
        )
        actions = {
            1: {
                "action_type": "push",
                "target_team": 2,
                "target_slot": 1,
            },
            2: {"action_type": "run"},
            3: {"action_type": "recover"},
        }
        with mock.patch(
            "Game.raid_bosses.choose_boss_action",
            return_value={"action_type": "run"},
        ):
            result = resolve_raid_turn(
                state,
                {"unique_skill": {}, "ai_profile": {}},
                actions,
            )
        self.assertIs(result["state"], state)
        self.assertEqual(state.turn_number, 3)

    def test_raid_public_ui_keeps_four_racers_and_private_action_entry(self):
        allies = [
            make_racer(team=1, slot=slot, name=f"Ally {slot}", owner=slot)
            for slot in (1, 2, 3)
        ]
        boss = make_racer(
            team=2,
            slot=1,
            name="Dicta Striker",
            owner=-1,
        )
        inactive = [
            make_racer(
                team=2,
                slot=slot,
                name="Inactive",
                owner=-1,
                finished=True,
            )
            for slot in (2, 3)
        ]
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2000,
                bonus_stats=[],
            ),
            teams={1: allies, 2: [boss, *inactive]},
        )
        lobby = SimpleNamespace(
            id="ui-test",
            boss={"race": {"name": "Hakodate Kinen [G3] {1988}"}},
            members=[
                {
                    "user_id": slot,
                    "user": SimpleNamespace(display_name=f"Trainer {slot}"),
                }
                for slot in (1, 2, 3)
            ],
        )
        session = RaidRaceSession(lobby, state)
        embed = session.build_public_embed()
        view = RaidPublicView(session)

        self.assertEqual(len(embed.fields), 4)
        self.assertEqual(embed.fields[-1].name, "Weekly Raid Boss")
        self.assertEqual(
            [child.label for child in view.children],
            ["Select Action", "Simulate Rest (0/3)"],
        )

    def test_raid_simulation_requires_each_participant_and_can_be_withdrawn(self):
        allies = [
            make_racer(team=1, slot=slot, name=f"Ally {slot}", owner=slot)
            for slot in (1, 2, 3)
        ]
        boss = make_racer(team=2, slot=1, name="Boss", owner=-1)
        state = RaceState(
            conditions=RaceConditions(
                surface="turf",
                distance_category="medium",
                distance_meters=2000,
                bonus_stats=[],
            ),
            teams={1: allies, 2: [boss]},
        )
        lobby = SimpleNamespace(
            id="simulation-consent-test",
            boss={"race": {"name": "Test Raid"}},
            members=[
                {
                    "user_id": slot,
                    "user": SimpleNamespace(display_name=f"Trainer {slot}"),
                }
                for slot in (1, 2, 3)
            ],
        )
        session = RaidRaceSession(lobby, state)

        self.assertEqual(
            session.toggle_simulation_vote(1),
            {"voted": True, "all_agree": False, "votes": 1, "participants": 3},
        )
        self.assertEqual(session.toggle_simulation_vote(2)["all_agree"], False)
        self.assertEqual(session.toggle_simulation_vote(2)["voted"], False)
        self.assertEqual(session.simulation_vote_count(), 1)
        self.assertTrue(session.toggle_simulation_vote(2)["voted"])
        final_vote = session.toggle_simulation_vote(3)
        self.assertTrue(final_vote["all_agree"])
        self.assertEqual(final_vote["votes"], 3)
        self.assertEqual(
            session.simulated_action_for(allies[0])["action_type"],
            "run",
        )
        allies[0].stamina_remaining = allies[0].stamina_maximum * 0.25
        self.assertEqual(
            session.simulated_action_for(allies[0])["action_type"],
            "recover",
        )

    def test_fishing_board_is_one_unbreakable_fifteen_square_run(self):
        board = format_fishing_board(
            ["black"] * 4
            + ["red", "yellow", "green", "blue", "green", "yellow", "red"]
            + ["black"] * 4
        )
        self.assertNotIn("\n", board)
        self.assertNotIn(" ", board)
        self.assertEqual(board.count("\u2060"), 14)

    def test_existing_title_art_is_resolved_from_discord_asset_folder(self):
        path = title_image_path(
            {
                "display_name": "Shatterer of the 37-Year Record",
                "image_filename": "Shatterer of the 37-Year Record.png",
            }
        )
        self.assertIsNotNone(path)
        self.assertTrue(path.is_file())

    def test_support_and_rarity_filters_accept_requested_command_forms(self):
        self.assertEqual(
            normalize_support_category_filter("scenario-link"),
            "scenario link",
        )
        self.assertEqual(
            parse_inventory_filters("support", "speed SSR"),
            ("speed", 3),
        )
        self.assertEqual(
            parse_inventory_filters("support", "scenario link sr"),
            ("scenario link", 2),
        )
        self.assertEqual(
            parse_inventory_filters("trainee", "2 stars"),
            (None, 2),
        )
        self.assertEqual(
            parse_inventory_filters("trainee", "4★"),
            (None, 4),
        )
        self.assertEqual(
            parse_inventory_filters("trainee", "5 current stars"),
            (None, 5),
        )
        self.assertEqual(
            parse_inventory_filters("trainee", "0"),
            (None, 0),
        )
        self.assertEqual(
            parse_inventory_filters("trainee", "locked"),
            (None, 0),
        )
        with self.assertRaises(ValueError):
            parse_inventory_filters("trainee", "6")
        self.assertTrue(
            support_matches_category(
                10001,
                {"type": "intelligence"},
                "wit",
            )
        )

    def test_trainee_inventory_filters_current_stars_and_locked_pieces(self):
        trainees = [
            {"card_id": 101, "current_stars": 5},
            {"card_id": 102, "current_stars": 2},
        ]
        pieces = [
            {"card_id": 101, "quantity": 20},
            {"card_id": 102, "quantity": 30},
            {"card_id": 201, "quantity": 40},
        ]

        filtered, filtered_pieces = filter_trainee_inventory(
            trainees,
            pieces,
            5,
        )
        self.assertEqual([row["card_id"] for row in filtered], [101])
        self.assertEqual([row["card_id"] for row in filtered_pieces], [101])

        locked, locked_pieces = filter_trainee_inventory(
            trainees,
            pieces,
            0,
        )
        self.assertEqual(locked, [])
        self.assertEqual([row["card_id"] for row in locked_pieces], [201])

    def test_trainee_inventory_sort_uses_current_stars_before_locked_base_stars(self):
        lookup = {
            101: {"rarity": 1},
            102: {"rarity": 3},
            201: {"rarity": 3},
            202: {"rarity": 1},
        }
        rows = [
            {
                "card_id": 101,
                "owned": True,
                "current_stars": 5,
                "star_pieces": 10,
            },
            {
                "card_id": 102,
                "owned": True,
                "current_stars": 2,
                "star_pieces": 500,
            },
            {"card_id": 201, "owned": False, "star_pieces": 10},
            {"card_id": 202, "owned": False, "star_pieces": 900},
        ]

        rows.sort(key=lambda row: trainee_inventory_sort_key(row, lookup))
        self.assertEqual([row["card_id"] for row in rows], [101, 102, 201, 202])


class HistoricalCacheRegressionTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(Path(self.temp_dir.name) / "game_data.db")
        database.initialize_database()

    def tearDown(self):
        database.DATABASE_PATH = self.previous_database_path
        self.temp_dir.cleanup()

    @staticmethod
    def _payload(year, month, marker=None):
        return {
            "circle": {"circle_id": 123},
            "members": [
                {
                    "viewer_id": 1,
                    "year": year,
                    "month": month,
                    "daily_fans": [0, marker or month],
                }
            ],
        }

    def _write_existing_history(self, end_date):
        months = get_history_months(end_date)
        newest = months[-1]
        for year, month in months:
            upsert_snapshot(
                1,
                f"{year:04d}-{month:02d}",
                self._payload(year, month),
                snapshot_type="historical_final"
                if (year, month) < newest
                else "current",
                finalized=(year, month) < newest,
            )

    def _response_for_request(self, request_mock, published=True, marker=None):
        async def request(year, month, **kwargs):
            if published:
                payload = self._payload(
                    year,
                    month,
                    marker=marker,
                )
            else:
                payload = {"members": []}
            return SimpleNamespace(payload=payload)

        request_mock.side_effect = request

    def test_completed_months_are_cached_after_one_final_refresh(self):
        self._write_existing_history(date(2026, 7, 1))
        with (
            mock.patch(
                "club.historical_import.require_project_config",
                return_value={"api_key": "test", "circle_id": 123},
            ),
            mock.patch(
                "club.historical_import.effective_data_date",
                return_value=date(2026, 8, 5),
            ),
            mock.patch(
                "club.historical_import.get_circle_snapshot",
                new_callable=mock.AsyncMock,
            ) as request_mock,
            mock.patch("club.historical_import.get_uma_moe_cache"),
        ):
            self._response_for_request(request_mock)
            update_history()
            requested_months = [
                (call.args[0], call.args[1])
                for call in request_mock.call_args_list
            ]
            self.assertEqual(requested_months, [(2026, 8), (2026, 7)])
            self.assertTrue(snapshot_is_finalized(1, "2026-07"))

            request_mock.reset_mock()
            self._response_for_request(request_mock)
            update_history()
            requested_months = [
                (call.args[0], call.args[1])
                for call in request_mock.call_args_list
            ]
            self.assertEqual(requested_months, [(2026, 8)])

    def test_previous_month_waits_until_current_month_is_published(self):
        self._write_existing_history(date(2026, 7, 1))
        with (
            mock.patch(
                "club.historical_import.require_project_config",
                return_value={"api_key": "test", "circle_id": 123},
            ),
            mock.patch(
                "club.historical_import.effective_data_date",
                return_value=date(2026, 8, 1),
            ),
            mock.patch(
                "club.historical_import.get_circle_snapshot",
                new_callable=mock.AsyncMock,
            ) as request_mock,
            mock.patch("club.historical_import.get_uma_moe_cache"),
        ):
            self._response_for_request(request_mock, published=False)
            update_history()

        requested_months = [
            (call.args[0], call.args[1])
            for call in request_mock.call_args_list
        ]
        self.assertEqual(requested_months, [(2026, 8)])
        self.assertFalse(snapshot_is_finalized(1, "2026-07"))

    def test_force_refresh_replaces_a_completed_cached_month(self):
        self._write_existing_history(date(2026, 8, 1))
        self.assertTrue(snapshot_is_finalized(1, "2026-07"))
        with (
            mock.patch(
                "club.historical_import.require_project_config",
                return_value={"api_key": "test", "circle_id": 123},
            ),
            mock.patch(
                "club.historical_import.effective_data_date",
                return_value=date(2026, 8, 5),
            ),
            mock.patch(
                "club.historical_import.get_circle_snapshot",
                new_callable=mock.AsyncMock,
            ) as request_mock,
            mock.patch("club.historical_import.get_uma_moe_cache"),
        ):
            self._response_for_request(request_mock, marker=999)
            update_history(force_month="2026-07")

        self.assertEqual(request_mock.call_count, 1)
        refreshed = load_historical_months(1)["2026-07"]
        self.assertEqual(refreshed["members"][0]["daily_fans"][-1], 999)


class ClubPlayerReferenceRegressionTest(unittest.TestCase):
    def test_club_player_helpers_accept_viewer_ids_and_names(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "Discord Bot" / "bot.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        helper_names = {
            "find_player",
            "find_player_with_remaining_text",
            "parse_graph_players",
        }
        helper_nodes = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in helper_names
        ]
        namespace = {}
        exec(
            compile(
                ast.fix_missing_locations(ast.Module(helper_nodes, type_ignores=[])),
                filename=str(root / "Discord Bot" / "bot.py"),
                mode="exec",
            ),
            namespace,
        )

        members = {
            "782017004183": {"name": "Rainsurge"},
            "419445888093": {"name": "quangzq"},
        }

        self.assertEqual(
            namespace["find_player"]("782017004183", members),
            ("782017004183", members["782017004183"]),
        )
        self.assertEqual(
            namespace["find_player"]("RAINSURGE", members),
            ("782017004183", members["782017004183"]),
        )
        self.assertEqual(
            namespace["find_player_with_remaining_text"](
                "419445888093 reliable during reports", members
            ),
            ("419445888093", members["419445888093"], "reliable during reports"),
        )
        self.assertEqual(
            namespace["parse_graph_players"](
                "782017004183 quangzq", members
            ),
            ["Rainsurge", "quangzq"],
        )


class CharacterDialogueStyleRegressionTest(unittest.TestCase):
    def test_character_dialogue_avoids_em_and_en_dashes(self):
        root = Path(__file__).resolve().parents[1]
        for relative_path in (
            Path("Game/race_dialogue.py"),
            Path("Game/race_result_dialogue.py"),
        ):
            source = (root / relative_path).read_text(encoding="utf-8")
            self.assertNotIn("—", source, f"{relative_path} uses an em dash")
            self.assertNotIn("–", source, f"{relative_path} uses an en dash")


if __name__ == "__main__":
    unittest.main()
