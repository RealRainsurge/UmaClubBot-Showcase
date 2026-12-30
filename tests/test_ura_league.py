import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from Game import database
from Game.database import database_connection
from Game.race_engine import RaceConditions, RaceState, RaceUma
from Game.ura_league import (
    _seed_tournament,
    claim_pending_reports,
    get_standings,
    initialize_ura_league_tables,
    process_ura_calendar,
    record_league_result,
)


class UraLeagueTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(Path(self.temp_dir.name) / "game_data.db")
        database.initialize_database()
        database.initialize_extended_feature_tables()
        initialize_ura_league_tables()

    def tearDown(self):
        database.DATABASE_PATH = self.old_database_path
        self.temp_dir.cleanup()

    def add_player(self, user_id, name, carats=100_000):
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO players (
                    user_id, display_name, carats, created_at, updated_at,
                    economy_started_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, name, carats, now, now, now, now),
            )

    def test_wins_sort_before_percentage(self):
        for user_id, name in ((1, "A"), (2, "B"), (3, "C")):
            self.add_player(user_id, name)
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO ura_seasons (month_key, started_at)
                VALUES ('2026-08', ?)
                """,
                (now,),
            )
            for user_id, wins, losses in ((1, 17, 4), (2, 17, 0), (3, 16, 0)):
                connection.execute(
                    """
                    INSERT INTO ura_participants (
                        month_key, user_id, wins, losses, joined_at
                    ) VALUES ('2026-08', ?, ?, ?, ?)
                    """,
                    (user_id, wins, losses, now),
                )
        rows = get_standings("2026-08")
        self.assertEqual([row["user_id"] for row in rows], [2, 1, 3])

    def test_weekly_update_is_queued_on_day_eight_once_and_claimed_once(self):
        with mock.patch(
            "Game.ura_league.effective_data_date",
            return_value=date(2026, 8, 7),
        ):
            process_ura_calendar(True)
        with database_connection() as connection:
            day_seven = connection.execute(
                """
                SELECT COUNT(*) AS total FROM ura_reports
                WHERE report_key = '2026-08:weekly:7'
                """
            ).fetchone()["total"]
        self.assertEqual(day_seven, 0)

        with mock.patch(
            "Game.ura_league.effective_data_date",
            return_value=date(2026, 8, 8),
        ):
            process_ura_calendar(True)
            process_ura_calendar(True)
        with database_connection() as connection:
            day_eight = connection.execute(
                """
                SELECT COUNT(*) AS total FROM ura_reports
                WHERE report_key = '2026-08:weekly:7'
                """
            ).fetchone()["total"]
        self.assertEqual(day_eight, 1)
        first_claim = claim_pending_reports("worker-one")
        second_claim = claim_pending_reports("worker-two")
        self.assertTrue(first_claim)
        self.assertEqual(second_claim, [])

    def test_record_regular_season_result(self):
        self.add_player(1, "Winner")
        self.add_player(2, "Loser")
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO ura_seasons (month_key, started_at)
                VALUES ('2026-08', ?)
                """,
                (now,),
            )
            challenge_id = connection.execute(
                """
                INSERT INTO challenges (
                    challenger_id, opponent_id, wager, challenge_type,
                    status, created_at, league_month,
                    league_challenger_game_number,
                    league_opponent_game_number
                ) VALUES (1, 2, 30, 'season', 'completed', ?, '2026-08', 1, 1)
                """,
                (now,),
            ).lastrowid
            race_id = connection.execute(
                """
                INSERT INTO races (
                    challenge_id, player_one_id, player_two_id, winner_id,
                    wager, status, started_at, completed_at
                ) VALUES (?, 1, 2, 1, 30, 'completed', ?, ?)
                """,
                (challenge_id, now, now),
            ).lastrowid
        conditions = RaceConditions("turf", "mile", 1600, [])
        racers = []
        for owner_id, team_number, position in ((1, 1, 1600), (2, 2, 1500)):
            racers.append(
                RaceUma(
                    owner_id=owner_id,
                    team_number=team_number,
                    team_slot=1,
                    trainee_card_id=owner_id * 100,
                    display_name=f"Uma {owner_id}",
                    current_stars=5,
                    build_stats={
                        name: 1000
                        for name in ("speed", "stamina", "power", "guts", "wit")
                    },
                    aptitudes={},
                    mood="normal",
                    mood_modifier=0,
                    race_stats={
                        name: 1000
                        for name in ("speed", "stamina", "power", "guts", "wit")
                    },
                    support_snapshot=[],
                    position=position,
                    finished=owner_id == 1,
                    finish_turn=5 if owner_id == 1 else None,
                    finish_fraction=0.5 if owner_id == 1 else None,
                )
            )
        state = RaceState(
            conditions,
            {1: [racers[0]], 2: [racers[1]]},
            turn_number=6,
            completed=True,
            winner_team=1,
            winner_owner_id=1,
            winning_uma_slot=1,
        )
        self.assertTrue(record_league_result(race_id, 1, state))
        rows = get_standings("2026-08")
        self.assertEqual(rows[0]["wins"], 1)
        self.assertEqual(rows[1]["losses"], 1)

    def test_top_sixteen_create_bracket_and_rewards(self):
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO ura_seasons (month_key, started_at)
                VALUES ('2026-08', ?)
                """,
                (now,),
            )
        for user_id in range(1, 17):
            self.add_player(user_id, f"Player {user_id}")
            with database_connection() as connection:
                connection.execute(
                    """
                    INSERT INTO ura_participants (
                        month_key, user_id, wins, losses, joined_at
                    ) VALUES ('2026-08', ?, ?, ?, ?)
                    """,
                    (user_id, 22 - user_id, user_id - 1, now),
                )
        self.assertTrue(_seed_tournament("2026-08"))
        with database_connection() as connection:
            series_count = connection.execute(
                "SELECT COUNT(*) AS total FROM ura_series"
            ).fetchone()["total"]
            reward_count = connection.execute(
                "SELECT COUNT(*) AS total FROM ura_rewards"
            ).fetchone()["total"]
        self.assertEqual(series_count, 8)
        self.assertEqual(reward_count, 16)


if __name__ == "__main__":
    unittest.main()
