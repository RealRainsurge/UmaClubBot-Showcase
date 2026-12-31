"""Monthly URA League regular season and postseason tournament."""

import copy
import json
import random
import re
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

from app_core.time_utils import effective_data_date

from .carat_balance import apply_carat_delta, lock_carat_balance
from .database import database_connection, utc_now_string
from .club_state import load_members
from .game_config import MOOD_STAT_MODIFIERS
from .held_items import APTITUDE_ITEM_KEY, HELD_ITEM_DEFINITIONS, get_held_items
from .race_engine import (
    RaceConditions,
    RaceState,
    RaceUma,
    add_public_event,
    calculate_pre_race_stats,
    generate_race_conditions,
    roll_late_start,
)
from .stats import calculate_uma_stats, roll_mood
from .support_decks import deck_is_complete
from .teams import team_is_complete
from .titles import grant_title
from .unique_skills import set_held_unique_skill_ids


SEASON_GAMES = 21
SEASON_WAGER = 30
OPPONENT_GAME_LIMIT = 4
TOURNAMENT_SIZE = 16
SERIES_WINS_REQUIRED = 4

ROUND_SCHEDULE = {
    "round_of_16": 23,
    "quarterfinals": 24,
    "semifinals": 25,
    "finals": 27,
}
ROUND_LABELS = {
    "round_of_16": "Round of 16",
    "quarterfinals": "Quarterfinals",
    "semifinals": "Semifinals",
    "finals": "Finals",
}
NEXT_ROUND = {
    "round_of_16": "quarterfinals",
    "quarterfinals": "semifinals",
    "semifinals": "finals",
}
MILESTONES = {
    "qualifier": (1_000, "Playoff Qualifier"),
    "quarterfinalist": (2_000, "Dark Horse"),
    "semifinalist": (3_000, "Title Contender"),
    "finalist": (4_000, "Championship Finalist"),
    "champion": (5_000, "Champion"),
}


def initialize_ura_league_tables():
    """Compatibility hook; numbered migrations own the URA schema."""


def current_month_key():
    return effective_data_date().strftime("%Y-%m")


def season_phase(data_date=None):
    day = (data_date or effective_data_date()).day
    if day <= 21:
        return "regular_season"
    if day == 22:
        return "tiebreaks"
    if day == 23:
        return "round_of_16"
    if day == 24:
        return "quarterfinals"
    if day == 25:
        return "semifinals"
    if day == 26:
        return "break"
    if day == 27:
        return "finals"
    if day == 28:
        return "celebration"
    return "inactive"


def phase_label(phase=None):
    phase = phase or season_phase()
    return {
        "regular_season": "Regular Season",
        "tiebreaks": "Tiebreak Day",
        "round_of_16": "Round of 16",
        "quarterfinals": "Quarterfinals",
        "semifinals": "Semifinals",
        "break": "Tournament Break",
        "finals": "Finals",
        "celebration": "Final Report",
        "inactive": "Offseason",
    }[phase]


def ordinal(number):
    number = int(number)
    suffix = "th"
    if number % 100 not in (11, 12, 13):
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def ensure_season(channel_enabled, month_key=None, *, club_id=1):
    """Create only during Days 1-21; otherwise resume existing data."""
    month_key = month_key or current_month_key()
    if not channel_enabled:
        suspend_league(month_key, club_id=club_id)
        return None
    created = False
    with database_connection() as connection:
        row = connection.execute(
            "SELECT * FROM ura_seasons WHERE club_id = ? AND month_key = ?",
            (int(club_id), month_key),
        ).fetchone()
        if row is None:
            if effective_data_date().day > 21:
                return None
            now = utc_now_string()
            connection.execute(
                """
                INSERT INTO ura_seasons (club_id, month_key, status, started_at)
                VALUES (?, ?, 'regular_season', ?)
                """,
                (int(club_id), month_key, now),
            )
            created = True
            row = connection.execute(
                "SELECT * FROM ura_seasons WHERE club_id = ? AND month_key = ?",
                (int(club_id), month_key),
            ).fetchone()
        elif row["suspended_at"] is not None:
            connection.execute(
                """UPDATE ura_seasons SET suspended_at = NULL
                   WHERE club_id = ? AND month_key = ?""",
                (int(club_id), month_key),
            )
    if created:
        _create_report(
            f"{month_key}:season-start",
            month_key,
            "season_start",
            (
                f"The {month_key} URA League regular season has begun!\n\n"
                "• Challenge another player with `!season @player`.\n"
                "• Each game uses a fixed 30-Carat wager.\n"
                "• You may play up to 21 regular-season games and up to four "
                "against the same opponent.\n"
                "• A complete team and all three complete support decks are "
                "required.\n"
                "• Complete all 21 games to qualify for the 16-player "
                "tournament.\n"
                "• View the table at any time with `!season standings`."
            ),
            club_id=club_id,
        )
    return dict(row) if row else None


def suspend_league(month_key=None, *, club_id=1):
    month_key = month_key or current_month_key()
    now = utc_now_string()
    with database_connection() as connection:
        row = connection.execute(
            "SELECT 1 FROM ura_seasons WHERE club_id = ? AND month_key = ?",
            (int(club_id), month_key),
        ).fetchone()
        if row is None:
            return False
        connection.execute(
            """
            UPDATE ura_seasons
            SET suspended_at = COALESCE(suspended_at, ?)
            WHERE club_id = ? AND month_key = ?
            """,
            (now, int(club_id), month_key),
        )
        connection.execute(
            """
            UPDATE challenges
            SET status = 'cancelled', resolved_at = ?
            WHERE status = 'pending'
              AND league_month = ?
              AND club_id = ?
              AND challenge_type IN ('season', 'season_tiebreak', 'tournament')
            """,
            (now, month_key, int(club_id)),
        )
    return True


def _require_ready(user_id):
    if not team_is_complete(user_id):
        raise ValueError("Both trainers must have three equipped trainees.")
    for slot in range(1, 4):
        if not deck_is_complete(user_id, slot):
            raise ValueError(
                f"Team slot {slot} must have all six supports equipped."
            )


def _participant_row(connection, month_key, user_id, club_id=1):
    return connection.execute(
        """
        SELECT * FROM ura_participants
        WHERE club_id = ? AND month_key = ? AND user_id = ?
        """,
        (int(club_id), month_key, int(user_id)),
    ).fetchone()


def participant_record(user_id, month_key=None, *, club_id=1):
    month_key = month_key or current_month_key()
    with database_connection() as connection:
        row = _participant_row(connection, month_key, user_id, club_id)
    return dict(row) if row else None


def _regular_games(row):
    return int(row["wins"]) + int(row["losses"]) if row else 0


def active_series_for_user(user_id, month_key=None, *, club_id=1):
    month_key = month_key or current_month_key()
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT * FROM ura_series
            WHERE club_id = ? AND month_key = ? AND status = 'active'
              AND (player_one_id = ? OR player_two_id = ?)
            ORDER BY series_id DESC LIMIT 1
            """,
            (int(club_id), month_key, int(user_id), int(user_id)),
        ).fetchone()
    return dict(row) if row else None


def create_league_challenge(
    challenger_id,
    opponent_id,
    channel_enabled=True,
    *,
    club_id=1,
    guild_id=None,
    installation_id=None,
):
    from .challenges import (
        get_active_race_row, get_pending_challenge_for_user,
        lock_available_challenge_players,
    )

    expire_league_challenges(club_id=club_id)
    challenger_id = int(challenger_id)
    opponent_id = int(opponent_id)
    if not channel_enabled:
        raise ValueError("URA League is disabled because its channel is not configured.")
    season = ensure_season(True, club_id=club_id)
    if season is None:
        raise ValueError("This month's URA League was not active before Day 22.")
    if challenger_id == opponent_id:
        raise ValueError("You cannot challenge yourself.")
    if get_active_race_row(challenger_id):
        raise ValueError("You are already in a race.")
    if get_active_race_row(opponent_id):
        raise ValueError("That trainer is already in a race.")
    if get_pending_challenge_for_user(
        challenger_id,
        club_id=club_id,
        guild_id=guild_id,
        installation_id=installation_id,
    ):
        raise ValueError("You already have a pending challenge.")
    if get_pending_challenge_for_user(
        opponent_id,
        club_id=club_id,
        guild_id=guild_id,
        installation_id=installation_id,
    ):
        raise ValueError("That trainer already has a pending challenge.")
    _require_ready(challenger_id)
    _require_ready(opponent_id)

    month_key = current_month_key()
    phase = season_phase()
    series_id = None
    if phase == "regular_season":
        challenge_type = "season"
        with database_connection() as connection:
            first = _participant_row(connection, month_key, challenger_id, club_id)
            second = _participant_row(connection, month_key, opponent_id, club_id)
            first_games = _regular_games(first)
            second_games = _regular_games(second)
            if first_games >= SEASON_GAMES:
                raise ValueError("You already completed all 21 Regular Season games.")
            if second_games >= SEASON_GAMES:
                raise ValueError("That trainer already completed all 21 games.")
            repeats = connection.execute(
                """
                SELECT COUNT(*) AS total FROM ura_games
                WHERE club_id = ? AND month_key = ? AND game_type = 'season'
                  AND ((player_one_id = ? AND player_two_id = ?)
                    OR (player_one_id = ? AND player_two_id = ?))
                """,
                (
                    int(club_id),
                    month_key,
                    challenger_id,
                    opponent_id,
                    opponent_id,
                    challenger_id,
                ),
            ).fetchone()["total"]
            if int(repeats) >= OPPONENT_GAME_LIMIT:
                raise ValueError(
                    "You already faced this trainer four times this season."
                )
        challenger_game = first_games + 1
        opponent_game = second_games + 1
        wager = SEASON_WAGER
    elif phase == "tiebreaks":
        challenge_type = "season_tiebreak"
        challenger_game = None
        opponent_game = None
        wager = 0
        # Tiebreak day is intentionally free. Only tied, fully qualified
        # trainers may use it.
        standings = get_standings(month_key, club_id=club_id)
        unresolved_groups = {}
        for row in standings:
            if row["games"] != SEASON_GAMES:
                continue
            key = (
                row["wins"],
                row["pct"],
                row["mini_pct"],
                row["mini_wins"],
                round(row["sos"], 9),
                round(row["dpt"], 9),
                row["tiebreak_wins"],
            )
            unresolved_groups.setdefault(key, []).append(row["user_id"])
        tied = {
            user_id
            for group in unresolved_groups.values()
            if len(group) > 1
            for user_id in group
        }
        if challenger_id not in tied or opponent_id not in tied:
            raise ValueError("Day 22 races are only for unresolved Season ties.")
    elif phase in ROUND_SCHEDULE:
        challenge_type = "tournament"
        wager = SEASON_WAGER
        series = active_series_for_user(
            challenger_id,
            month_key,
            club_id=club_id,
        )
        if series is None:
            raise ValueError("You do not have an active Tournament series.")
        if series["round_key"] != phase:
            raise ValueError("Your assigned Tournament round is not active today.")
        assigned = {int(series["player_one_id"]), int(series["player_two_id"])}
        if {challenger_id, opponent_id} != assigned:
            raise ValueError("You may only challenge your assigned opponent.")
        if series["winner_id"] is not None:
            raise ValueError("This Tournament series is already complete.")
        series_id = int(series["series_id"])
        challenger_game = (
            int(series["player_one_wins"])
            + int(series["player_two_wins"])
            + 1
        )
        opponent_game = challenger_game
    else:
        raise ValueError(f"URA League games are unavailable during {phase_label()}.")

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=10)
    with database_connection() as connection:
        balances = lock_available_challenge_players(connection, challenger_id, opponent_id)
        for user_id, label in ((challenger_id, "You"), (opponent_id, "That trainer")):
            if balances[user_id] < wager:
                raise ValueError(f"{label} cannot afford the {wager:,}-Carat wager.")
        cursor = connection.execute(
            """
            INSERT INTO challenges (
                challenger_id, opponent_id, wager, challenge_type,
                status, created_at, expires_at, league_month,
                league_series_id, league_game_number,
                league_challenger_game_number, league_opponent_game_number,
                club_id, guild_id, installation_id
            ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                challenger_id,
                opponent_id,
                wager,
                challenge_type,
                now.isoformat(),
                expires_at.isoformat(),
                month_key,
                series_id,
                challenger_game if challenge_type == "tournament" else None,
                challenger_game,
                opponent_game,
                int(club_id),
                None if guild_id is None else str(guild_id),
                installation_id,
            ),
        )
        if series_id is not None:
            player_column = (
                "player_one_present"
                if challenger_id == int(series["player_one_id"])
                else "player_two_present"
            )
            connection.execute(
                f"""UPDATE ura_series SET {player_column} = 1
                    WHERE club_id = ? AND series_id = ?""",
                (int(club_id), series_id),
            )
    return {
        "challenge_id": int(cursor.lastrowid),
        "challenge_type": challenge_type,
        "month_key": month_key,
        "wager": wager,
        "challenger_game_number": challenger_game,
        "opponent_game_number": opponent_game,
        "series_id": series_id,
        "expires_at": expires_at.isoformat(),
    }


def validate_league_acceptance(challenge):
    expires_at = challenge["expires_at"]
    if expires_at:
        expires = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        if expires <= datetime.now(timezone.utc):
            expire_league_challenges(club_id=int(challenge["club_id"] or 1))
            raise ValueError("This URA League challenge has expired.")
    challenge_type = str(challenge["challenge_type"] or "")
    expected = {
        "season": "regular_season",
        "season_tiebreak": "tiebreaks",
    }.get(challenge_type)
    if challenge_type == "tournament":
        with database_connection() as connection:
            series = connection.execute(
                "SELECT * FROM ura_series WHERE club_id = ? AND series_id = ?",
                (
                    int(challenge["club_id"] or 1),
                    int(challenge["league_series_id"]),
                ),
            ).fetchone()
        if series is None or series["status"] != "active":
            raise ValueError("This Tournament series is no longer active.")
        expected = str(series["round_key"])
    if expected is not None and season_phase() != expected:
        raise ValueError(
            f"This challenge belonged to {phase_label(expected)} and can no "
            f"longer begin during {phase_label()}."
        )


def capture_loadout(user_id):
    team = []
    for slot in range(1, 4):
        calculated = calculate_uma_stats(user_id, slot)
        if calculated is None:
            raise ValueError(f"Team slot {slot} is empty.")
        card_id = int(calculated["trainee_card_id"])
        held_items = get_held_items(user_id, card_id)
        with database_connection() as connection:
            pal_rows = connection.execute(
                """
                SELECT deck_slot, support_id, speed, stamina, power, guts, wit
                FROM pal_support_allocations
                WHERE user_id = ? AND team_slot = ?
                ORDER BY deck_slot
                """,
                (int(user_id), slot),
            ).fetchall()
        team.append(
            {
                "team_slot": slot,
                "trainee_card_id": card_id,
                "display_name": calculated["display_name"],
                "current_stars": int(calculated["current_stars"]),
                "base_stars": int(calculated["base_stars"]),
                "exact_stats": calculated["exact_stats"],
                "display_stats": calculated["display_stats"],
                "stat_bonuses": calculated["stat_bonuses"],
                "aptitudes": calculated["aptitudes"],
                "supports": calculated["supports"],
                "pal_allocations": [dict(row) for row in pal_rows],
                "mood_distribution": calculated["mood_distribution"],
                # Keep singular fields for existing series snapshots, while new
                # snapshots preserve both held-item slots.
                "held_item_key": held_items[0]["item_key"] if held_items else None,
                "held_item_data": held_items[0].get("item_data") if held_items else None,
                "held_items": [
                    {"item_key": item["item_key"], "item_data": item.get("item_data"),
                     "slot_number": int(item["slot_number"])}
                    for item in held_items
                ],
            }
        )
    return {"user_id": int(user_id), "team": team}


def _team_from_loadout(snapshot, team_number, conditions, force_great=False):
    racers = []
    for build in snapshot["team"]:
        if force_great:
            mood = "great"
            mood_modifier = float(MOOD_STAT_MODIFIERS["great"])
        else:
            mood_result = roll_mood(build["mood_distribution"])
            mood = mood_result["mood"]
            mood_modifier = float(mood_result["stat_modifier"])
        race_stats = calculate_pre_race_stats(
            build["exact_stats"], build["aptitudes"], mood_modifier, conditions
        )["race_stats"]
        late = roll_late_start(race_stats["wit"])
        uma = RaceUma(
            owner_id=int(snapshot["user_id"]),
            team_number=int(team_number),
            team_slot=int(build["team_slot"]),
            trainee_card_id=int(build["trainee_card_id"]),
            display_name=build["display_name"],
            current_stars=int(build["current_stars"]),
            build_stats=copy.deepcopy(build["exact_stats"]),
            aptitudes=copy.deepcopy(build["aptitudes"]),
            mood=mood,
            mood_modifier=mood_modifier,
            race_stats=copy.deepcopy(race_stats),
            support_snapshot=copy.deepcopy(build["supports"]),
            stamina_maximum=float(race_stats["stamina"]),
            stamina_remaining=float(race_stats["stamina"]),
            late_start=bool(late["late_start"]),
        )
        held_items = build.get("held_items") or [
            {"item_key": build.get("held_item_key")}
            if build.get("held_item_key") else {}
        ]
        set_held_unique_skill_ids(
            uma,
            [
                definition.get("skill_id")
                for item in held_items
                if (definition := HELD_ITEM_DEFINITIONS.get(item.get("item_key"), {})).get(
                    "type"
                ) == "raid_unique"
            ],
        )
        racers.append(uma)
    return racers


def create_locked_race_state(first_snapshot, second_snapshot, conditions, finals=False):
    state = RaceState(
        conditions=conditions,
        teams={
            1: _team_from_loadout(first_snapshot, 1, conditions, finals),
            2: _team_from_loadout(second_snapshot, 2, conditions, finals),
        },
    )
    for team_number, team in state.teams.items():
        for uma in team:
            if uma.late_start:
                add_public_event(
                    state,
                    f"{uma.display_name} from Team {team_number} had a Late Start.",
                )
    return state


def prepare_tournament_race(challenge, conditions=None):
    """Return a locked RaceState and optional first-game scouting reports."""
    if str(challenge["challenge_type"]) != "tournament":
        return None, None
    series_id = int(challenge["league_series_id"])
    club_id = int(challenge["club_id"] or 1)
    with database_connection() as connection:
        series = connection.execute(
            "SELECT * FROM ura_series WHERE club_id = ? AND series_id = ?",
            (club_id, series_id),
        ).fetchone()
        if series is None or series["status"] != "active":
            raise ValueError("This Tournament series is no longer active.")
        first_game = series["snapshot_one_json"] is None
        if first_game:
            snapshot_one = capture_loadout(int(series["player_one_id"]))
            snapshot_two = capture_loadout(int(series["player_two_id"]))
            connection.execute(
                """
                UPDATE ura_series
                SET snapshot_one_json = ?, snapshot_two_json = ?,
                    player_one_present = 1, player_two_present = 1
                WHERE club_id = ? AND series_id = ?
                """,
                (
                    json.dumps(snapshot_one, ensure_ascii=False),
                    json.dumps(snapshot_two, ensure_ascii=False),
                    club_id,
                    series_id,
                ),
            )
        else:
            snapshot_one = json.loads(series["snapshot_one_json"])
            snapshot_two = json.loads(series["snapshot_two_json"])
    conditions = conditions or generate_race_conditions()
    finals = str(series["round_key"]) == "finals"
    state = create_locked_race_state(
        snapshot_one, snapshot_two, conditions, finals=finals
    )
    scouting = None
    if first_game:
        scouting = {
            int(series["player_one_id"]): format_scouting_report(snapshot_two),
            int(series["player_two_id"]): format_scouting_report(snapshot_one),
        }
    return state, scouting


def format_scouting_report(snapshot):
    lines = ["Your opponent's locked loadout for this series:"]
    for build in snapshot["team"]:
        stats = ", ".join(
            f"{key.title()} {float(value):,.0f}"
            for key, value in build["exact_stats"].items()
        )
        aptitudes = ", ".join(
            f"{key.title()} {value}" for key, value in build["aptitudes"].items()
        )
        support_lines = []
        for item in build["supports"]:
            limit_break = item.get("limit_break")
            limit_break_text = (
                "MLB" if limit_break is not None and int(limit_break) == 4
                else f"{int(limit_break or 0)}LB"
            )
            effect = ", ".join(
                f"{name.title()} +{float(value):,.0f}"
                for name, value in item.get("effect", {}).items()
                if float(value)
            ) or "no direct stats"
            support_lines.append(
                f"{item['display_name']} ({limit_break_text}; {effect})"
            )
        supports = "; ".join(support_lines)
        pal_text = "; ".join(
            "Slot {deck_slot}: Speed {speed}, Stamina {stamina}, Power {power}, "
            "Guts {guts}, Wit {wit}".format(**allocation)
            for allocation in build.get("pal_allocations", [])
        ) or "None"
        held = ", ".join(
            HELD_ITEM_DEFINITIONS.get(item.get("item_key"), {}).get("name", "Unknown")
            for item in (build.get("held_items") or [{"item_key": build.get("held_item_key")}])
            if item.get("item_key")
        ) or "None"
        lines.extend(
            [
                "",
                f"Slot {build['team_slot']}: {build['display_name']} — "
                f"{build['current_stars']} stars",
                f"Stats: {stats}",
                f"Growth rates: {build['stat_bonuses']}",
                f"Aptitudes: {aptitudes}",
                f"Supports: {supports}",
                f"Pal allocations: {pal_text}",
                "Scenario-link effects are included in the locked support stats.",
                f"Held items: {held}",
            ]
        )
    return "\n".join(lines)[:3900]


def league_race_label(challenge):
    challenge_type = str(challenge.get("challenge_type") or "")
    if challenge_type == "season":
        return (
            f"{ordinal(challenge['league_challenger_game_number'])} Regular Season "
            f"game for the challenger • "
            f"{ordinal(challenge['league_opponent_game_number'])} for the opponent"
        )
    if challenge_type == "season_tiebreak":
        return "Day 22 Regular Season tiebreak"
    if challenge_type == "tournament":
        return f"Tournament series Game {int(challenge['league_game_number'])}"
    return ""


def _race_metrics(state):
    if state is None:
        return {}
    turn_count = max(1, int(state.turn_number) - 1)
    metrics = {"players": {}, "umas": []}
    tracked = getattr(state, "_league_metrics", {}).get("umas", {})
    for team in state.teams.values():
        owner_id = int(team[0].owner_id)
        distance = sum(max(0.0, float(uma.position)) for uma in team)
        metrics["players"][str(owner_id)] = {
            "distance": distance,
            "turns": turn_count,
        }
        ordered = sorted(
            [uma for side in state.teams.values() for uma in side],
            key=lambda uma: (
                int(uma.finish_turn or 10_000),
                float(uma.finish_fraction or 1.0),
                -float(uma.position),
            ),
        )
        finish_map = {
            (int(uma.team_number), int(uma.team_slot)): index
            for index, uma in enumerate(ordered, 1)
        }
        for uma in team:
            tracked_uma = tracked.get(
                f"{owner_id}:{int(uma.trainee_card_id)}", {}
            )
            metrics["umas"].append(
                {
                    "user_id": owner_id,
                    "trainee_card_id": int(uma.trainee_card_id),
                    "display_name": uma.display_name,
                    "finish": finish_map[(int(uma.team_number), int(uma.team_slot))],
                    "individual_win": (
                        int(uma.team_number) == int(state.winner_team)
                        and int(uma.team_slot) == int(state.winning_uma_slot)
                    ),
                    "distance": max(0.0, float(uma.position)),
                    "turns": turn_count,
                    "push_impact": int(tracked_uma.get("push_impact", 0)),
                    "successful_actions": int(
                        tracked_uma.get("successful_actions", 0)
                    ),
                    "comeback_win": int(tracked_uma.get("comeback_win", 0)),
                }
            )
    return metrics


def record_league_result(race_id, winner_id, state=None, *, connection=None):
    """Persist the league outcome inside settlement or in a standalone recovery transaction."""
    race_id = int(race_id)
    now = utc_now_string()
    with (database_connection() if connection is None else nullcontext(connection)) as connection:
        race = connection.execute(
            """
            SELECT r.player_one_id, r.player_two_id, r.status AS race_status,
                   r.winner_id AS settled_winner_id, c.*
            FROM races r JOIN challenges c ON c.challenge_id = r.challenge_id
            WHERE r.race_id = ?
            """,
            (race_id,),
        ).fetchone()
        if race is None or race["challenge_type"] not in (
            "season", "season_tiebreak", "tournament"
        ):
            return False
        if race["race_status"] != "completed" or race["settled_winner_id"] != int(winner_id):
            raise ValueError("League result must match the completed race winner.")
        for user_id in sorted((int(race["player_one_id"]), int(race["player_two_id"]))):
            if lock_carat_balance(connection, user_id) is None:
                raise ValueError("League participant account does not exist.")
        club_id = int(race["club_id"] or 1)
        if connection.execute(
            "SELECT 1 FROM ura_games WHERE club_id = ? AND race_id = ?",
            (club_id, race_id),
        ).fetchone():
            return False
        month_key = str(race["league_month"])
        first_id = int(race["player_one_id"])
        second_id = int(race["player_two_id"])
        metrics = _race_metrics(state)
        inserted = connection.execute(
            """
            INSERT INTO ura_games (
                club_id, race_id, month_key, game_type, series_id,
                player_one_id, player_two_id, winner_id,
                player_one_game_number, player_two_game_number,
                metrics_json, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (club_id, race_id) DO NOTHING
            """,
            (
                club_id,
                race_id,
                month_key,
                race["challenge_type"],
                race["league_series_id"],
                first_id,
                second_id,
                int(winner_id),
                race["league_challenger_game_number"],
                race["league_opponent_game_number"],
                json.dumps(metrics, ensure_ascii=False),
                now,
            ),
        )
        if inserted.rowcount != 1:
            return False
        if race["challenge_type"] == "season":
            for user_id in (first_id, second_id):
                connection.execute(
                    """
                    INSERT OR IGNORE INTO ura_participants (
                        club_id, month_key, user_id, joined_at
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (club_id, month_key, user_id, now),
                )
                player_metrics = metrics.get("players", {}).get(str(user_id), {})
                is_winner = user_id == int(winner_id)
                connection.execute(
                    """
                    UPDATE ura_participants
                    SET wins = wins + ?, losses = losses + ?,
                        distance_total = distance_total + ?,
                        turn_total = turn_total + ?,
                        current_streak = CASE
                            WHEN ? = 1 THEN
                                CASE WHEN current_streak >= 0
                                    THEN current_streak + 1 ELSE 1 END
                            ELSE CASE WHEN current_streak <= 0
                                    THEN current_streak - 1 ELSE -1 END
                        END
                    WHERE club_id = ? AND month_key = ? AND user_id = ?
                    """,
                    (
                        1 if is_winner else 0,
                        0 if is_winner else 1,
                        float(player_metrics.get("distance", 0)),
                        int(player_metrics.get("turns", 0)),
                        1 if is_winner else 0,
                        club_id,
                        month_key,
                        user_id,
                    ),
                )
        elif race["challenge_type"] == "tournament":
            series_id = int(race["league_series_id"])
            series = connection.execute(
                "SELECT * FROM ura_series WHERE club_id = ? AND series_id = ?",
                (club_id, series_id),
            ).fetchone()
            column = (
                "player_one_wins"
                if int(winner_id) == int(series["player_one_id"])
                else "player_two_wins"
            )
            connection.execute(
                f"""UPDATE ura_series SET {column} = {column} + 1
                    WHERE club_id = ? AND series_id = ?""",
                (club_id, series_id),
            )
            for user_id in (first_id, second_id):
                connection.execute(
                    """
                    UPDATE players SET
                        tournament_games = tournament_games + 1,
                        tournament_wins = tournament_wins + ?,
                        tournament_losses = tournament_losses + ?
                    WHERE user_id = ?
                    """,
                    (
                        1 if user_id == int(winner_id) else 0,
                        0 if user_id == int(winner_id) else 1,
                        user_id,
                    ),
                )
            updated = connection.execute(
                "SELECT * FROM ura_series WHERE club_id = ? AND series_id = ?",
                (club_id, series_id),
            ).fetchone()
            if max(int(updated["player_one_wins"]), int(updated["player_two_wins"])) >= 4:
                connection.execute(
                    """
                    UPDATE ura_series SET winner_id = ?, status = 'completed',
                        completed_at = ? WHERE club_id = ? AND series_id = ?
                    """,
                    (int(winner_id), now, club_id, series_id),
                )
        stage = "tournament" if race["challenge_type"] == "tournament" else "season"
        for uma in metrics.get("umas", []):
            connection.execute(
                """
                INSERT INTO ura_uma_stats (
                    club_id, month_key, stage, user_id, trainee_card_id, display_name,
                    appearances, individual_wins, finish_total,
                    distance_total, turn_total, push_impact,
                    successful_actions, comeback_wins
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    club_id, month_key, stage, user_id, trainee_card_id
                )
                DO UPDATE SET
                    appearances = ura_uma_stats.appearances + 1,
                    individual_wins = ura_uma_stats.individual_wins
                        + excluded.individual_wins,
                    finish_total = ura_uma_stats.finish_total
                        + excluded.finish_total,
                    distance_total = ura_uma_stats.distance_total
                        + excluded.distance_total,
                    turn_total = ura_uma_stats.turn_total
                        + excluded.turn_total
                    , push_impact = ura_uma_stats.push_impact
                        + excluded.push_impact
                    , successful_actions = ura_uma_stats.successful_actions
                        + excluded.successful_actions
                    , comeback_wins = ura_uma_stats.comeback_wins
                        + excluded.comeback_wins
                """,
                (
                    club_id,
                    month_key,
                    stage,
                    int(uma["user_id"]),
                    int(uma["trainee_card_id"]),
                    uma["display_name"],
                    1 if uma["individual_win"] else 0,
                    float(uma["finish"]),
                    float(uma["distance"]),
                    int(uma["turns"]),
                    int(uma.get("push_impact", 0)),
                    int(uma.get("successful_actions", 0)),
                    int(uma.get("comeback_win", 0)),
                ),
            )
    return True


def get_standings(month_key=None, *, club_id=1):
    month_key = month_key or current_month_key()
    club_id = int(club_id)
    with database_connection() as connection:
        participants = connection.execute(
            """
            SELECT p.*, a.club_viewer_id,
                   COALESCE(a.display_name, CAST(p.user_id AS TEXT)) AS name
            FROM ura_participants p
            LEFT JOIN players a ON a.user_id = p.user_id
            WHERE p.club_id = ? AND p.month_key = ?
            """,
            (club_id, month_key),
        ).fetchall()
        games = connection.execute(
            """
            SELECT * FROM ura_games
            WHERE club_id = ? AND month_key = ? AND game_type = 'season'
            """,
            (club_id, month_key),
        ).fetchall()
        tiebreaks = connection.execute(
            """
            SELECT winner_id FROM ura_games
            WHERE club_id = ? AND month_key = ?
              AND game_type = 'season_tiebreak'
            """,
            (club_id, month_key),
        ).fetchall()
    lookup = {int(row["user_id"]): row for row in participants}
    tiebreak_wins = {}
    for game in tiebreaks:
        winner_id = int(game["winner_id"])
        tiebreak_wins[winner_id] = tiebreak_wins.get(winner_id, 0) + 1
    club_members = load_members(club_id)
    records = []
    for participant in participants:
        wins = int(participant["wins"])
        losses = int(participant["losses"])
        total = wins + losses
        pct = wins / total if total else 0.0
        dpt = (
            float(participant["distance_total"]) / int(participant["turn_total"])
            if int(participant["turn_total"])
            else 0.0
        )
        opponents = []
        for game in games:
            if int(game["player_one_id"]) == int(participant["user_id"]):
                opponents.append(int(game["player_two_id"]))
            elif int(game["player_two_id"]) == int(participant["user_id"]):
                opponents.append(int(game["player_one_id"]))
        opponent_pcts = []
        for opponent_id in opponents:
            opponent = lookup.get(opponent_id)
            if not opponent:
                continue
            excluded_wins = 0
            excluded_losses = 0
            for game in games:
                game_players = {
                    int(game["player_one_id"]),
                    int(game["player_two_id"]),
                }
                if game_players != {int(participant["user_id"]), opponent_id}:
                    continue
                if int(game["winner_id"]) == opponent_id:
                    excluded_wins += 1
                else:
                    excluded_losses += 1
            adjusted_wins = int(opponent["wins"]) - excluded_wins
            adjusted_losses = int(opponent["losses"]) - excluded_losses
            opponent_total = adjusted_wins + adjusted_losses
            if opponent_total:
                opponent_pcts.append(adjusted_wins / opponent_total)
        sos = sum(opponent_pcts) / len(opponent_pcts) if opponent_pcts else 0.0
        club_name = club_members.get(str(participant["club_viewer_id"]), {}).get(
            "name"
        )
        records.append(
            {
                "user_id": int(participant["user_id"]),
                "name": str(club_name or participant["name"]),
                "wins": wins,
                "losses": losses,
                "games": total,
                "pct": pct,
                "dpt": dpt,
                "streak": int(participant["current_streak"]),
                "sos": sos,
                "qualified": total == SEASON_GAMES,
                "tiebreak_wins": tiebreak_wins.get(
                    int(participant["user_id"]), 0
                ),
            }
        )
    base_groups = {}
    for row in records:
        base_groups.setdefault((row["wins"], row["pct"]), []).append(row)
    for group in base_groups.values():
        tied_ids = {row["user_id"] for row in group}
        for row in group:
            mini_wins = 0
            mini_losses = 0
            for game in games:
                game_players = {
                    int(game["player_one_id"]),
                    int(game["player_two_id"]),
                }
                if row["user_id"] not in game_players or not game_players <= tied_ids:
                    continue
                if int(game["winner_id"]) == row["user_id"]:
                    mini_wins += 1
                else:
                    mini_losses += 1
            mini_total = mini_wins + mini_losses
            row["mini_pct"] = mini_wins / mini_total if mini_total else 0.0
            row["mini_wins"] = mini_wins
    # Wins are deliberately first: 17-4 ranks above 16-0. PCT separates
    # equal-win records, so 17-0 ranks above 17-4.
    records.sort(
        key=lambda row: (
            -row["wins"],
            -row["pct"],
            -row["mini_pct"],
            -row["mini_wins"],
            -row["sos"],
            -row["dpt"],
            -row["tiebreak_wins"],
            row["name"].casefold(),
        )
    )
    numeric_rank = 0
    day = effective_data_date().day
    for index, row in enumerate(records, 1):
        if day >= 22 and not row["qualified"]:
            row["rank"] = "E"
        else:
            numeric_rank += 1
            row["rank"] = numeric_rank
        row["position"] = index
    return records


def format_standings(month_key=None, *, club_id=1):
    rows = get_standings(month_key, club_id=club_id)
    if not rows:
        return "No URA League games have been completed yet."
    formatted_rows = []
    for row in rows:
        streak = (
            f"W{row['streak']}" if row["streak"] > 0
            else f"L{abs(row['streak'])}" if row["streak"] < 0
            else "—"
        )
        formatted_rows.append({
            "rank": str(row["rank"]),
            "name": str(row["name"]),
            "wins": str(row["wins"]),
            "losses": str(row["losses"]),
            "pct": f"{row['pct']:.3f}",
            "dpt": f"{row['dpt']:.1f}",
            "streak": streak,
            "status": f"{row['games']}/{SEASON_GAMES}",
        })
    columns = (
        ("rank", "RK"),
        ("wins", "W"),
        ("losses", "L"),
        ("pct", "PCT"),
        ("dpt", "DPT"),
        ("streak", "STRK"),
        ("status", "Status"),
    )
    widths = {
        key: max(len(heading), *(len(row[key]) for row in formatted_rows))
        for key, heading in columns
    }

    def table_line(values):
        return "  ".join(
            str(values[key]).ljust(widths[key])
            for key, _heading in columns
        ).rstrip()

    heading_values = {key: heading for key, heading in columns}
    lines = [f"`{table_line(heading_values)}`"]
    for row in formatted_rows:
        safe_line = table_line(row).replace("`", "ˋ")
        lines.append(f"`{safe_line}`")
        safe_name = row["name"].replace("`", "ˋ")
        lines.append(f"`    Name: {safe_name}`")
    qualified = sum(1 for row in rows if row["qualified"])
    pace = (
        "The Tournament is eligible to proceed."
        if qualified >= TOURNAMENT_SIZE
        else f"{TOURNAMENT_SIZE-qualified} more qualifiers are required."
    )
    return "\n".join(lines) + "\n\n" + f"**{qualified}** qualified. {pace}"


def _slug(value):
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def _grant_carats_once(
    connection,
    month_key,
    user_id,
    reward_key,
    amount,
    reason,
    *,
    club_id=1,
):
    existing = connection.execute(
        """
        SELECT 1 FROM ura_rewards
        WHERE month_key = ? AND user_id = ? AND reward_key = ?
        """,
        (month_key, int(user_id), reward_key),
    ).fetchone()
    if existing:
        return False
    now = utc_now_string()
    balances = apply_carat_delta(connection, user_id, amount, now)
    if balances is None:
        return False
    before, after = balances
    connection.execute(
        """
        INSERT INTO carat_transactions (
            user_id, amount, balance_before, balance_after, reason,
            reference_type, reference_id, created_at
        ) VALUES (?, ?, ?, ?, ?, 'ura_league_reward', ?, ?)
        """,
        (
            int(user_id),
            int(amount),
            before,
            after,
            reason,
            f"club:{int(club_id)}:{month_key}:{reward_key}",
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO ura_rewards (
            club_id, month_key, user_id, reward_key, amount, granted_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (int(club_id), month_key, int(user_id), reward_key, int(amount), now),
    )
    return True


def grant_milestone(month_key, user_id, milestone, *, club_id=1):
    amount, title_suffix = MILESTONES[milestone]
    with database_connection() as connection:
        granted = _grant_carats_once(
            connection,
            month_key,
            user_id,
            milestone,
            amount,
            f"{month_key} URA League {title_suffix} reward",
            club_id=club_id,
        )
    display_name = f"{month_key} {title_suffix}"
    grant_title(
        user_id,
        f"ura_{month_key}_{_slug(title_suffix)}",
        display_name,
        unlock_requirement=f"Reach {title_suffix} status in the {month_key} URA League.",
    )
    return granted


def _create_report(report_key, month_key, report_type, content, *, club_id=1):
    with database_connection() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO ura_reports (
                club_id, report_key, month_key, report_type, content, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                int(club_id),
                report_key,
                month_key,
                report_type,
                content,
                utc_now_string(),
            ),
        )


def _seed_tournament(month_key, *, club_id=1):
    standings = [
        row for row in get_standings(month_key, club_id=club_id)
        if row["qualified"]
    ]
    if len(standings) < TOURNAMENT_SIZE:
        with database_connection() as connection:
            connection.execute(
                """
                UPDATE ura_seasons SET tournament_cancelled = 1,
                    regular_finalized_at = COALESCE(regular_finalized_at, ?),
                    status = 'no_tournament'
                WHERE club_id = ? AND month_key = ?
                """,
                (utc_now_string(), int(club_id), month_key),
            )
        _create_report(
            f"{month_key}:seeds",
            month_key,
            "seeds",
            f"The {month_key} URA Tournament will not be held. Only "
            f"{len(standings)} players completed all 21 games; 16 were required.",
            club_id=club_id,
        )
        return False
    qualifiers = standings[:TOURNAMENT_SIZE]
    now = utc_now_string()
    with database_connection() as connection:
        for seed, row in enumerate(qualifiers, 1):
            connection.execute(
                """
                UPDATE ura_participants SET seed = ?
                WHERE club_id = ? AND month_key = ? AND user_id = ?
                """,
                (seed, int(club_id), month_key, row["user_id"]),
            )
        pairs = [(index, TOURNAMENT_SIZE + 1 - index) for index in range(1, 9)]
        by_seed = {index: row for index, row in enumerate(qualifiers, 1)}
        for slot, (first_seed, second_seed) in enumerate(pairs, 1):
            connection.execute(
                """
                INSERT OR IGNORE INTO ura_series (
                    club_id, month_key, round_key, bracket_slot,
                    player_one_id, player_two_id,
                    player_one_seed, player_two_seed, created_at
                ) VALUES (?, ?, 'round_of_16', ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(club_id),
                    month_key,
                    slot,
                    by_seed[first_seed]["user_id"],
                    by_seed[second_seed]["user_id"],
                    first_seed,
                    second_seed,
                    now,
                ),
            )
        connection.execute(
            """
            UPDATE ura_seasons SET tournament_created_at = ?,
                regular_finalized_at = COALESCE(regular_finalized_at, ?),
                status = 'tournament'
            WHERE club_id = ? AND month_key = ?
            """,
            (now, now, int(club_id), month_key),
        )
    for row in qualifiers:
        grant_milestone(
            month_key,
            row["user_id"],
            "qualifier",
            club_id=club_id,
        )
    seed_lines = [
        f"#{seed} {row['name']} ({row['wins']}-{row['losses']})"
        for seed, row in enumerate(qualifiers, 1)
    ]
    _create_report(
        f"{month_key}:seeds",
        month_key,
        "seeds",
        "The Top 16 are set.\n" + "\n".join(seed_lines),
        club_id=club_id,
    )
    return True


def _award_title(month_key, row, award_key, award_name, *, club_id=1):
    display_name = f"{month_key} {award_name}"
    grant_title(
        int(row["user_id"]),
        f"ura_{month_key}_{award_key}",
        display_name,
        unlock_requirement=(
            f"Earn {award_name} with {row['display_name']} in the "
            f"{month_key} URA League."
        ),
    )
    return f"**{award_name}:** {row['display_name']} (<@{row['user_id']}>)"


def finalize_regular_awards(month_key, *, club_id=1):
    report_key = f"{month_key}:regular_awards"
    with database_connection() as connection:
        existing = connection.execute(
            """SELECT content FROM ura_reports
               WHERE club_id = ? AND report_key = ?""",
            (int(club_id), report_key),
        ).fetchone()
        if existing:
            return existing["content"]
        rows = [
            dict(row)
            for row in connection.execute(
                """
                SELECT * FROM ura_uma_stats
                WHERE club_id = ? AND month_key = ? AND stage = 'season'
                  AND appearances >= 17
                """,
                (int(club_id), month_key),
            ).fetchall()
        ]
    if not rows:
        content = "No Umamusume reached the 17-game award requirement."
        _create_report(
            report_key,
            month_key,
            "regular_awards",
            content,
            club_id=club_id,
        )
        return content
    for row in rows:
        row["average_finish"] = row["finish_total"] / row["appearances"]
        row["dpt"] = (
            row["distance_total"] / row["turn_total"]
            if row["turn_total"] else 0
        )
    mvu = sorted(
        rows,
        key=lambda row: (
            -row["individual_wins"],
            -row["successful_actions"],
            row["average_finish"],
            -row["dpt"],
            row["trainee_card_id"],
        ),
    )[0]
    lines = [
        _award_title(
            month_key,
            mvu,
            "mvu",
            "Most Valuable Umamusume",
            club_id=club_id,
        )
    ]
    duel_rows = [row for row in rows if row["push_impact"] > 0]
    if duel_rows:
        duom = sorted(
            duel_rows,
            key=lambda row: (
                -row["push_impact"],
                -row["successful_actions"],
                row["average_finish"],
                row["trainee_card_id"],
            ),
        )[0]
        lines.append(
            _award_title(
                month_key,
                duom,
                "duom",
                "Dueling Umamusume",
                club_id=club_id,
            )
        )
    comeback_rows = [row for row in rows if row["comeback_wins"] > 0]
    if comeback_rows:
        cuom = sorted(
            comeback_rows,
            key=lambda row: (
                -row["comeback_wins"],
                -row["individual_wins"],
                row["average_finish"],
                row["trainee_card_id"],
            ),
        )[0]
        lines.append(
            _award_title(
                month_key,
                cuom,
                "cuom",
                "Comeback Umamusume",
                club_id=club_id,
            )
        )
    content = "Regular Season awards\n" + "\n".join(lines)
    _create_report(
        report_key,
        month_key,
        "regular_awards",
        content,
        club_id=club_id,
    )
    return content


def finalize_finals_mvu(month_key, *, club_id=1):
    report_key = f"{month_key}:fmvu"
    with database_connection() as connection:
        existing = connection.execute(
            """SELECT content FROM ura_reports
               WHERE club_id = ? AND report_key = ?""",
            (int(club_id), report_key),
        ).fetchone()
        if existing:
            return existing["content"]
        games = connection.execute(
            """
            SELECT g.metrics_json FROM ura_games g
            JOIN ura_series s ON s.series_id = g.series_id
            WHERE g.club_id = ? AND g.month_key = ?
              AND g.game_type = 'tournament'
              AND s.club_id = g.club_id
              AND s.round_key = 'finals'
            """,
            (int(club_id), month_key),
        ).fetchall()
    totals = {}
    for game in games:
        metrics = json.loads(game["metrics_json"] or "{}")
        for uma in metrics.get("umas", []):
            key = (int(uma["user_id"]), int(uma["trainee_card_id"]))
            row = totals.setdefault(
                key,
                {
                    "user_id": key[0],
                    "trainee_card_id": key[1],
                    "display_name": uma["display_name"],
                    "individual_wins": 0,
                    "comeback_wins": 0,
                    "push_impact": 0,
                    "successful_actions": 0,
                    "finish_total": 0,
                    "appearances": 0,
                    "distance_total": 0,
                    "turn_total": 0,
                },
            )
            row["individual_wins"] += int(bool(uma.get("individual_win")))
            row["comeback_wins"] += int(uma.get("comeback_win", 0))
            row["push_impact"] += int(uma.get("push_impact", 0))
            row["successful_actions"] += int(uma.get("successful_actions", 0))
            row["finish_total"] += float(uma.get("finish", 0))
            row["appearances"] += 1
            row["distance_total"] += float(uma.get("distance", 0))
            row["turn_total"] += int(uma.get("turns", 0))
    if not totals:
        content = "No Finals MVU could be calculated."
    else:
        candidates = list(totals.values())
        for row in candidates:
            row["average_finish"] = row["finish_total"] / row["appearances"]
            row["dpt"] = (
                row["distance_total"] / row["turn_total"]
                if row["turn_total"] else 0
            )
        winner = sorted(
            candidates,
            key=lambda row: (
                -row["individual_wins"],
                -row["comeback_wins"],
                -row["push_impact"],
                -row["successful_actions"],
                row["average_finish"],
                -row["dpt"],
                row["trainee_card_id"],
            ),
        )[0]
        content = _award_title(
            month_key,
            winner,
            "finals_mvu",
            "Finals Most Valuable Umamusume",
            club_id=club_id,
        )
    _create_report(
        report_key,
        month_key,
        "fmvu",
        content,
        club_id=club_id,
    )
    return content


def _proven_nonresponse(connection, series, user_id, *, club_id=1):
    rows = connection.execute(
        """
        SELECT expired_at FROM ura_nonresponses
        WHERE club_id = ? AND series_id = ? AND opponent_id = ?
        ORDER BY expired_at
        """,
        (int(club_id), int(series["series_id"]), int(user_id)),
    ).fetchall()
    if len(rows) < 2:
        return False
    first = datetime.fromisoformat(rows[0]["expired_at"])
    last = datetime.fromisoformat(rows[-1]["expired_at"])
    return (last - first).total_seconds() >= 1_800


def expire_league_challenges(*, club_id=1):
    now = datetime.now(timezone.utc)
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT * FROM challenges
            WHERE status = 'pending'
              AND challenge_type IN ('season', 'season_tiebreak', 'tournament')
              AND club_id = ?
              AND expires_at IS NOT NULL AND expires_at <= ?
            """,
            (int(club_id), now.isoformat()),
        ).fetchall()
        expired = 0
        for row in rows:
            transition = connection.execute(
                "UPDATE challenges SET status = 'expired', resolved_at = ? WHERE challenge_id = ? AND status = 'pending'",
                (now.isoformat(), int(row["challenge_id"])),
            )
            if transition.rowcount != 1:
                continue
            expired += 1
            if row["challenge_type"] == "tournament" and row["league_series_id"]:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO ura_nonresponses (
                        club_id, challenge_id, month_key, series_id,
                        challenger_id, opponent_id, expired_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(club_id),
                        int(row["challenge_id"]),
                        row["league_month"],
                        int(row["league_series_id"]),
                        int(row["challenger_id"]),
                        int(row["opponent_id"]),
                        now.isoformat(),
                    ),
                )
    return expired


def _resolve_round(month_key, round_key, force=False, *, club_id=1):
    with database_connection() as connection:
        series_rows = connection.execute(
            """
            SELECT * FROM ura_series
            WHERE club_id = ? AND month_key = ? AND round_key = ?
            ORDER BY bracket_slot
            """,
            (int(club_id), month_key, round_key),
        ).fetchall()
        if not series_rows:
            return []
        winners = []
        now = utc_now_string()
        for series in series_rows:
            winner_id = series["winner_id"]
            if winner_id is None and force:
                first_wins = int(series["player_one_wins"])
                second_wins = int(series["player_two_wins"])
                if first_wins > second_wins:
                    winner_id = int(series["player_one_id"])
                elif second_wins > first_wins:
                    winner_id = int(series["player_two_id"])
                else:
                    first_absent = _proven_nonresponse(
                        connection,
                        series,
                        int(series["player_one_id"]),
                        club_id=club_id,
                    )
                    second_absent = _proven_nonresponse(
                        connection,
                        series,
                        int(series["player_two_id"]),
                        club_id=club_id,
                    )
                    if first_absent and not second_absent:
                        winner_id = int(series["player_two_id"])
                    elif second_absent and not first_absent:
                        winner_id = int(series["player_one_id"])
                    elif int(series["player_one_present"]) != int(series["player_two_present"]):
                        winner_id = (
                            int(series["player_one_id"])
                            if int(series["player_one_present"])
                            else int(series["player_two_id"])
                        )
                    else:
                        winner_id = (
                            int(series["player_one_id"])
                            if int(series["player_one_seed"]) < int(series["player_two_seed"])
                            else int(series["player_two_id"])
                        )
                connection.execute(
                    """
                    UPDATE ura_series SET winner_id = ?, status = 'completed',
                        completed_at = ? WHERE club_id = ? AND series_id = ?
                    """,
                    (winner_id, now, int(club_id), int(series["series_id"])),
                )
            if winner_id is not None:
                winners.append(
                    {
                        "user_id": int(winner_id),
                        "seed": (
                            int(series["player_one_seed"])
                            if int(winner_id) == int(series["player_one_id"])
                            else int(series["player_two_seed"])
                        ),
                        "slot": int(series["bracket_slot"]),
                    }
                )
        return winners if len(winners) == len(series_rows) else []


def _create_next_round(month_key, previous_round, winners, *, club_id=1):
    round_key = NEXT_ROUND[previous_round]
    if not winners:
        return False
    winners.sort(key=lambda row: row["slot"])
    now = utc_now_string()
    with database_connection() as connection:
        if connection.execute(
            """SELECT 1 FROM ura_series
               WHERE club_id = ? AND month_key = ? AND round_key = ? LIMIT 1""",
            (int(club_id), month_key, round_key),
        ).fetchone():
            return False
        for index in range(0, len(winners), 2):
            first = winners[index]
            second = winners[index + 1]
            connection.execute(
                """
                INSERT INTO ura_series (
                    club_id, month_key, round_key, bracket_slot,
                    player_one_id, player_two_id,
                    player_one_seed, player_two_seed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(club_id),
                    month_key,
                    round_key,
                    index // 2 + 1,
                    first["user_id"],
                    second["user_id"],
                    first["seed"],
                    second["seed"],
                    now,
                ),
            )
    milestone = {
        "quarterfinals": "quarterfinalist",
        "semifinals": "semifinalist",
        "finals": "finalist",
    }[round_key]
    for winner in winners:
        grant_milestone(
            month_key,
            winner["user_id"],
            milestone,
            club_id=club_id,
        )
    _create_report(
        f"{month_key}:{round_key}",
        month_key,
        round_key,
        f"{ROUND_LABELS[previous_round]} completed. "
        f"The {ROUND_LABELS[round_key]} field is set.",
        club_id=club_id,
    )
    return True


def _complete_championship(month_key, winners, *, club_id=1):
    if len(winners) != 1:
        return False
    champion_id = winners[0]["user_id"]
    now = utc_now_string()
    with database_connection() as connection:
        season = connection.execute(
            """SELECT champion_id FROM ura_seasons
               WHERE club_id = ? AND month_key = ?""",
            (int(club_id), month_key),
        ).fetchone()
        if season and season["champion_id"] is not None:
            return False
        connection.execute(
            """
            UPDATE ura_seasons SET champion_id = ?, status = 'completed',
                completed_at = ? WHERE club_id = ? AND month_key = ?
            """,
            (champion_id, now, int(club_id), month_key),
        )
        connection.execute(
            "UPDATE players SET championships = championships + 1 WHERE user_id = ?",
            (champion_id,),
        )
        connection.execute(
            """
            INSERT INTO items (user_id, item_key, quantity, updated_at)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(user_id, item_key) DO UPDATE SET
                quantity = items.quantity + 1, updated_at = excluded.updated_at
            """,
            (champion_id, APTITUDE_ITEM_KEY, now),
        )
    grant_milestone(month_key, champion_id, "champion", club_id=club_id)
    _create_report(
        f"{month_key}:champion",
        month_key,
        "champion",
        f"<@{champion_id}> is the {month_key} URA League Champion!",
        club_id=club_id,
    )
    return True


def process_ura_calendar(channel_enabled, *, club_id=1):
    """Idempotently advance the calendar and queue reports."""
    month_key = current_month_key()
    season = ensure_season(channel_enabled, month_key, club_id=club_id)
    if not channel_enabled or season is None:
        return
    expire_league_challenges(club_id=club_id)
    day = effective_data_date().day
    for due_day, checkpoint in ((8, 7), (15, 14), (22, 21)):
        if day < due_day:
            continue
        _create_report(
            f"{month_key}:weekly:{checkpoint}",
            month_key,
            "weekly",
            f"{month_key} URA League update — Day {checkpoint}\n\n"
            f"{format_standings(month_key, club_id=club_id)}",
            club_id=club_id,
        )
    with database_connection() as connection:
        season_row = connection.execute(
            "SELECT * FROM ura_seasons WHERE club_id = ? AND month_key = ?",
            (int(club_id), month_key),
        ).fetchone()
    if (
        day >= 23
        and season_row["tournament_created_at"] is None
        and not int(season_row["tournament_cancelled"])
    ):
        finalize_regular_awards(month_key, club_id=club_id)
        _seed_tournament(month_key, club_id=club_id)
    current_round = season_phase()
    if current_round in ROUND_SCHEDULE:
        completed_winners = _resolve_round(
            month_key,
            current_round,
            force=False,
            club_id=club_id,
        )
        if completed_winners:
            _create_report(
                f"{month_key}:{current_round}:complete",
                month_key,
                current_round,
                f"The {ROUND_LABELS[current_round]} are complete.",
                club_id=club_id,
            )
    if day >= 24:
        winners = _resolve_round(
            month_key, "round_of_16", force=True, club_id=club_id
        )
        _create_next_round(
            month_key, "round_of_16", winners, club_id=club_id
        )
    if day >= 25:
        winners = _resolve_round(
            month_key, "quarterfinals", force=True, club_id=club_id
        )
        _create_next_round(
            month_key, "quarterfinals", winners, club_id=club_id
        )
    if day >= 27:
        winners = _resolve_round(
            month_key, "semifinals", force=True, club_id=club_id
        )
        _create_next_round(
            month_key, "semifinals", winners, club_id=club_id
        )
    if day >= 28:
        winners = _resolve_round(
            month_key, "finals", force=True, club_id=club_id
        )
        _complete_championship(month_key, winners, club_id=club_id)
        finalize_finals_mvu(month_key, club_id=club_id)
        _create_report(
            f"{month_key}:final",
            month_key,
            "final",
            f"Final {month_key} URA League report\n\n"
            f"{format_standings(month_key, club_id=club_id)}",
            club_id=club_id,
        )


def claim_pending_reports(claim_token, *, club_id=1):
    stale_before = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
    claimed = []
    with database_connection() as connection:
        connection.execute(
            "DELETE FROM ura_report_delivery_claims WHERE claimed_at < ?",
            (stale_before,),
        )
        rows = connection.execute(
            """
            SELECT reports.*
            FROM ura_reports AS reports
            LEFT JOIN ura_report_delivery_claims AS claims
              ON claims.club_id = reports.club_id
             AND claims.report_key = reports.report_key
            WHERE reports.club_id = ?
              AND reports.posted_at IS NULL AND claims.report_key IS NULL
            ORDER BY reports.created_at, reports.report_key
            """
            ,
            (int(club_id),),
        ).fetchall()
        for row in rows:
            result = connection.execute(
                """
                INSERT OR IGNORE INTO ura_report_delivery_claims (
                    club_id, report_key, claim_token, claimed_at
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    int(row["club_id"]),
                    str(row["report_key"]),
                    str(claim_token),
                    utc_now_string(),
                ),
            )
            if result.rowcount:
                claimed.append(dict(row))
    return claimed


def mark_report_posted(report_key, claim_token=None, *, club_id=1):
    with database_connection() as connection:
        connection.execute(
            """UPDATE ura_reports SET posted_at = ?
               WHERE club_id = ? AND report_key = ?""",
            (utc_now_string(), int(club_id), str(report_key)),
        )
        if claim_token is not None:
            connection.execute(
                """
                DELETE FROM ura_report_delivery_claims
                WHERE club_id = ? AND report_key = ? AND claim_token = ?
                """,
                (int(club_id), str(report_key), str(claim_token)),
            )


def release_report_claim(report_key, claim_token, *, club_id=1):
    with database_connection() as connection:
        connection.execute(
            """
            DELETE FROM ura_report_delivery_claims
            WHERE club_id = ? AND report_key = ? AND claim_token = ?
            """,
            (int(club_id), str(report_key), str(claim_token)),
        )


def dashboard_for_user(user_id, *, club_id=1):
    month_key = current_month_key()
    record = participant_record(user_id, month_key, club_id=club_id)
    phase = season_phase()
    lines = [
        f"**Month:** {month_key}",
        f"**Phase:** {phase_label(phase)}",
    ]
    if record:
        games = _regular_games(record)
        pct = int(record["wins"]) / games if games else 0
        dpt = (
            float(record["distance_total"]) / int(record["turn_total"])
            if int(record["turn_total"]) else 0
        )
        lines.extend(
            [
                f"**Regular Season:** {record['wins']}-{record['losses']} ({games}/21)",
                f"**PCT:** {pct:.3f}",
                f"**DPT:** {dpt:.1f}",
                f"**Status:** {'Qualified' if games == 21 else f'{21-games} games remaining'}",
            ]
        )
    else:
        lines.append("**Regular Season:** Not yet entered")
    series = active_series_for_user(user_id, month_key, club_id=club_id)
    if series:
        opponent_id = (
            int(series["player_two_id"])
            if int(series["player_one_id"]) == int(user_id)
            else int(series["player_one_id"])
        )
        own_wins = (
            int(series["player_one_wins"])
            if int(series["player_one_id"]) == int(user_id)
            else int(series["player_two_wins"])
        )
        opponent_wins = (
            int(series["player_two_wins"])
            if int(series["player_one_id"]) == int(user_id)
            else int(series["player_one_wins"])
        )
        lines.extend(
            [
                "",
                f"**{ROUND_LABELS[series['round_key']]}:** vs <@{opponent_id}>",
                f"**Series:** {own_wins}-{opponent_wins} (first to 4)",
            ]
        )
    return "\n".join(lines)
