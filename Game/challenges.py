import json
from datetime import datetime, timedelta, timezone

from .carat_balance import apply_carat_delta, lock_carat_balance
from .database import database_connection, utc_now_string
from .economy import InsufficientCaratsError
from .race_engine import (
    RaceConditions,
    create_race_state,
    generate_race_conditions,
    get_distance_category,
    race_state_to_dict,
)
from .racetracks import random_racetrack, validate_racetrack
from .support_decks import deck_is_complete
from .teams import team_is_complete

PENDING_CHALLENGE_MINUTES = 10


def _origin_matches(row, *, club_id=None, guild_id=None, installation_id=None):
    expected = (
        ("club_id", club_id, int),
        ("guild_id", guild_id, str),
        ("installation_id", installation_id, int),
    )
    for field, value, converter in expected:
        if value is None:
            continue
        stored = row[field]
        if stored is None or converter(stored) != converter(value):
            return False
    return True


def _require_matching_origin(
    row,
    *,
    club_id=None,
    guild_id=None,
    installation_id=None,
):
    if not _origin_matches(
        row,
        club_id=club_id,
        guild_id=guild_id,
        installation_id=installation_id,
    ):
        raise ValueError("That race request belongs to a different club server.")


def _require_race_ready(user_id: int) -> None:
    from .scenario_notices import require_race_acknowledgements
    require_race_acknowledgements((user_id,))
    if not team_is_complete(user_id):
        raise ValueError("Both trainers must have three equipped trainees.")
    for slot in range(1, 4):
        if not deck_is_complete(user_id, slot):
            raise ValueError(f"Team slot {slot} must have all six supports equipped.")


def get_active_race_row(user_id: int):
    with database_connection() as connection:
        return connection.execute(
            """
            SELECT *
            FROM races
            WHERE
                status IN ('preparing', 'active')
                AND (
                    player_one_id = ?
                    OR player_two_id = ?
                )
            ORDER BY race_id DESC
            LIMIT 1
            """,
            (int(user_id), int(user_id)),
        ).fetchone()


def get_pending_challenge_for_user(
    user_id: int,
    *,
    club_id=None,
    guild_id=None,
    installation_id=None,
):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM challenges
            WHERE
                status = 'pending'
                AND (
                    challenger_id = ?
                    OR opponent_id = ?
                )
            ORDER BY challenge_id DESC
            LIMIT 1
            """,
            (int(user_id), int(user_id)),
        ).fetchone()
    if row is not None and not _origin_matches(
        row,
        club_id=club_id,
        guild_id=guild_id,
        installation_id=installation_id,
    ):
        return None
    return row


def lock_available_challenge_players(connection, challenger_id, opponent_id, *, allow_pending=False):
    """Serialize competing challenge creation/acceptance across participants."""
    balances = {}
    for user_id in sorted((int(challenger_id), int(opponent_id))):
        row = lock_carat_balance(connection, user_id)
        if row is None:
            raise ValueError("Both trainers need game accounts.")
        balances[user_id] = int(row["carats"])
    ids = (int(challenger_id), int(opponent_id))
    from .scenario_notices import require_race_acknowledgements
    require_race_acknowledgements(ids, connection=connection)
    if connection.execute(
        "SELECT 1 FROM races WHERE status IN ('preparing', 'active') "
        "AND (player_one_id IN (?, ?) OR player_two_id IN (?, ?)) LIMIT 1",
        (*ids, *ids),
    ).fetchone() is not None:
        raise ValueError("One of the trainers is already in a race.")
    if not allow_pending and connection.execute(
        "SELECT 1 FROM challenges WHERE status = 'pending' "
        "AND (challenger_id IN (?, ?) OR opponent_id IN (?, ?)) LIMIT 1",
        (*ids, *ids),
    ).fetchone() is not None:
        raise ValueError("One of the trainers already has a pending challenge.")
    return balances


def _cancel_active_race(connection, race, now):
    race_id = int(race["race_id"])
    terminal = connection.execute(
        "UPDATE races SET status = 'cancelled' "
        "WHERE race_id = ? AND status IN ('preparing', 'active')",
        (race_id,),
    )
    if terminal.rowcount != 1:
        return False
    wager = int(race["wager"])
    if wager > 0:
        for user_id in sorted((int(race["player_one_id"]), int(race["player_two_id"]))):
            existing_refund = connection.execute(
                """
                SELECT 1
                FROM carat_transactions
                WHERE
                    user_id = ?
                    AND reference_type = 'race_wager_refund'
                    AND reference_id = ?
                """,
                (user_id, str(race_id)),
            ).fetchone()
            if existing_refund is not None:
                continue
            balances = apply_carat_delta(connection, user_id, wager, now)
            if balances is None:
                continue
            balance_before, balance_after = balances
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
                    user_id,
                    wager,
                    balance_before,
                    balance_after,
                    f"Race #{race_id} wager refund",
                    "race_wager_refund",
                    str(race_id),
                    now,
                ),
            )
    connection.execute(
        "UPDATE challenges SET status = 'cancelled', resolved_at = ? "
        "WHERE challenge_id = (SELECT challenge_id FROM races WHERE race_id = ?) "
        "AND status = 'accepted'",
        (now, race_id),
    )
    return True


def cancel_active_race(race_id):
    now = utc_now_string()
    with database_connection() as connection:
        race = connection.execute(
            """
            SELECT race_id, player_one_id, player_two_id, wager
            FROM races
            WHERE race_id = ? AND status IN ('preparing', 'active')
            """,
            (int(race_id),),
        ).fetchone()
        if race is None:
            return False
        return _cancel_active_race(connection, race, now)


def cancel_stale_active_races(*, started_before=None):
    """Refund interrupted races, optionally only those predating this process."""
    now = utc_now_string()
    with database_connection() as connection:
        query = """
            SELECT race_id, player_one_id, player_two_id, wager
            FROM races
            WHERE status IN ('preparing', 'active')
            """
        params = ()
        if started_before is not None:
            query += " AND started_at < ?"
            params = (started_before,)
        races = connection.execute(query, params).fetchall()
        return sum(_cancel_active_race(connection, race, now) for race in races)


def create_challenge(
    challenger_id: int,
    opponent_id: int,
    wager: int,
    *,
    club_id=None,
    guild_id=None,
    installation_id=None,
) -> dict:
    challenger_id = int(challenger_id)
    opponent_id = int(opponent_id)
    wager = int(wager)
    if challenger_id == opponent_id:
        raise ValueError("You cannot challenge yourself.")
    if wager < 0:
        raise ValueError("The wager cannot be negative.")
    if get_active_race_row(challenger_id):
        raise ValueError("You are already in a race.")
    if get_active_race_row(opponent_id):
        raise ValueError("That trainer is already in a race.")
    if get_pending_challenge_for_user(challenger_id):
        raise ValueError(
            "You already have a pending challenge. Cancel or resolve it first."
        )
    if get_pending_challenge_for_user(opponent_id):
        raise ValueError("That trainer already has a pending challenge.")
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=PENDING_CHALLENGE_MINUTES)
    with database_connection() as connection:
        balances = lock_available_challenge_players(connection, challenger_id, opponent_id)
        for user_id, label in ((challenger_id, "You"), (opponent_id, "That trainer")):
            if balances[user_id] < wager:
                raise InsufficientCaratsError(
                    f"{label} cannot afford the {wager:,}-carat wager."
                )
        cursor = connection.execute(
            """
            INSERT INTO challenges (
                challenger_id,
                opponent_id,
                wager,
                status,
                created_at,
                expires_at,
                club_id,
                guild_id,
                installation_id
            )
            VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                challenger_id,
                opponent_id,
                wager,
                now.isoformat(),
                expires_at.isoformat(),
                club_id,
                None if guild_id is None else str(guild_id),
                installation_id,
            ),
        )
        challenge_id = cursor.lastrowid
    return {
        "challenge_id": challenge_id,
        "challenger_id": challenger_id,
        "opponent_id": opponent_id,
        "wager": wager,
        "created_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
        "club_id": club_id,
        "guild_id": None if guild_id is None else str(guild_id),
        "installation_id": installation_id,
    }


def settle_race_wager(race_id, winner_id, race_state=None):
    race_id = int(race_id)
    winner_id = int(winner_id)
    now = utc_now_string()
    with database_connection() as connection:
        race = connection.execute(
            """
            SELECT
                races.player_one_id,
                races.player_two_id,
                races.wager,
                races.status,
                races.challenge_id,
                COALESCE(
                    challenges.challenge_type,
                    'race'
                ) AS challenge_type
            FROM races
            LEFT JOIN challenges
                ON races.challenge_id =
                challenges.challenge_id
            WHERE races.race_id = ?
            """,
            (race_id,),
        ).fetchone()
        if race is None:
            raise ValueError("Race could not be found.")
        if race["status"] not in {"preparing", "active"}:
            return False
        player_ids = {int(race["player_one_id"]), int(race["player_two_id"])}
        if winner_id not in player_ids:
            raise ValueError("The winner is not part of this race.")
        loser_id = next(user_id for user_id in player_ids if user_id != winner_id)
        wager = int(race["wager"])
        challenge_type = str(race["challenge_type"])
        terminal = connection.execute(
            "UPDATE races SET status = 'completed', winner_id = ?, completed_at = ? "
            "WHERE race_id = ? AND status IN ('preparing', 'active')",
            (winner_id, now, race_id),
        )
        if terminal.rowcount != 1:
            return False
        for user_id in sorted(player_ids):
            if lock_carat_balance(connection, user_id) is None:
                raise ValueError("A participant's account could not be found.")
        prize = wager * 2
        balances = apply_carat_delta(connection, winner_id, prize, now)
        if balances is None:
            raise ValueError("Winner's account could not be found.")
        balance_before, balance_after = balances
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
                winner_id,
                prize,
                balance_before,
                balance_after,
                f"Race #{race_id} wager winnings",
                "race_winnings",
                str(race_id),
                now,
            ),
        )
        #
        # Update competitive race records.
        # Practice races do not count.
        #
        if challenge_type != "practice":
            connection.execute(
                """
                UPDATE players
                SET
                    races_played = races_played + 1,
                    races_won = races_won + 1,
                    updated_at = ?
                WHERE user_id = ?
                """,
                (now, winner_id),
            )
            connection.execute(
                """
                UPDATE players
                SET
                    races_played = races_played + 1,
                    races_lost = races_lost + 1,
                    updated_at = ?
                WHERE user_id = ?
                """,
                (now, loser_id),
            )
        if race["challenge_id"] is not None:
            connection.execute(
                "UPDATE challenges SET status = 'completed', resolved_at = ? "
                "WHERE challenge_id = ? AND status = 'accepted'",
                (now, int(race["challenge_id"])),
            )
        if challenge_type in {"season", "season_tiebreak", "tournament"}:
            from .ura_league import record_league_result

            if not record_league_result(race_id, winner_id, state=race_state, connection=connection):
                raise ValueError("League result already recorded or unavailable.")
    return True


def create_practice_challenge(
    challenger_id,
    opponent_id,
    surface,
    distance_meters,
    venue,
    *,
    club_id=None,
    guild_id=None,
    installation_id=None,
):
    challenger_id = int(challenger_id)
    opponent_id = int(opponent_id)
    surface = str(surface).strip().lower()
    distance_meters = int(distance_meters)
    if challenger_id == opponent_id:
        raise ValueError("You cannot practice against yourself.")
    if surface not in {"turf", "dirt"}:
        raise ValueError("Surface must be Turf or Dirt.")
    venue = validate_racetrack(venue, surface)
    distance_category = get_distance_category(distance_meters)
    if get_active_race_row(challenger_id):
        raise ValueError("You are already in a race.")
    if get_active_race_row(opponent_id):
        raise ValueError("That trainer is already in a race.")
    if get_pending_challenge_for_user(challenger_id):
        raise ValueError("You already have a pending challenge.")
    if get_pending_challenge_for_user(opponent_id):
        raise ValueError("That trainer already has a pending challenge.")
    _require_race_ready(challenger_id)
    _require_race_ready(opponent_id)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=PENDING_CHALLENGE_MINUTES)
    with database_connection() as connection:
        lock_available_challenge_players(connection, challenger_id, opponent_id)
        cursor = connection.execute(
            """
            INSERT INTO challenges (
                challenger_id,
                opponent_id,
                wager,
                status,
                created_at,
                expires_at,
                challenge_type,
                practice_surface,
                practice_distance,
                practice_venue,
                club_id,
                guild_id,
                installation_id
            )
            VALUES (
                ?, ?, 0, 'pending',
                ?, ?, 'practice', ?, ?, ?, ?, ?, ?
            )
            """,
            (
                challenger_id,
                opponent_id,
                now.isoformat(),
                expires_at.isoformat(),
                surface,
                distance_meters,
                venue,
                club_id,
                None if guild_id is None else str(guild_id),
                installation_id,
            ),
        )
        challenge_id = cursor.lastrowid
    return {
        "challenge_id": challenge_id,
        "challenger_id": challenger_id,
        "opponent_id": opponent_id,
        "surface": surface,
        "distance_category": distance_category,
        "distance_meters": distance_meters,
        "venue": venue,
        "expires_at": expires_at.isoformat(),
    }


def decline_challenge(
    user_id: int,
    *,
    club_id=None,
    guild_id=None,
    installation_id=None,
) -> dict:
    user_id = int(user_id)
    now = utc_now_string()
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM challenges
            WHERE
                opponent_id = ?
                AND status = 'pending'
            ORDER BY challenge_id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            raise ValueError("You do not have a pending challenge to decline.")
        _require_matching_origin(
            row,
            club_id=club_id,
            guild_id=guild_id,
            installation_id=installation_id,
        )
        transition = connection.execute(
            """
            UPDATE challenges
            SET
                status = 'declined',
                resolved_at = ?
            WHERE challenge_id = ? AND status = 'pending'
            """,
            (now, int(row["challenge_id"])),
        )
        if transition.rowcount != 1:
            raise ValueError("This challenge is no longer pending.")
    return dict(row)


def cancel_challenge(
    user_id: int,
    *,
    club_id=None,
    guild_id=None,
    installation_id=None,
) -> dict:
    user_id = int(user_id)
    now = utc_now_string()
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM challenges
            WHERE
                challenger_id = ?
                AND status = 'pending'
            ORDER BY challenge_id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            raise ValueError("You do not have a pending challenge to cancel.")
        _require_matching_origin(
            row,
            club_id=club_id,
            guild_id=guild_id,
            installation_id=installation_id,
        )
        transition = connection.execute(
            """
            UPDATE challenges
            SET
                status = 'cancelled',
                resolved_at = ?
            WHERE challenge_id = ? AND status = 'pending'
            """,
            (now, int(row["challenge_id"])),
        )
        if transition.rowcount != 1:
            raise ValueError("This challenge is no longer pending.")
    return dict(row)


def linked_race_viewers(club_id, player_ids, *, connection=None):
    """Resolve only active club members, using one read for both trainers."""
    if connection is None:
        with database_connection() as current:
            return linked_race_viewers(club_id, player_ids, connection=current)
    ids = tuple(sorted({int(user_id) for user_id in player_ids}))
    if len(ids) != 2:
        raise ValueError("Both trainers must belong to this club.")
    rows = connection.execute(
        "SELECT DISTINCT p.user_id,p.club_viewer_id FROM players p "
        "JOIN club_memberships m ON m.viewer_id=p.club_viewer_id "
        "WHERE m.club_id=? AND m.left_at IS NULL AND p.user_id IN (?,?)",
        (int(club_id), *ids),
    ).fetchall()
    viewers = {int(row["user_id"]): str(row["club_viewer_id"]) for row in rows}
    if set(viewers) != set(ids):
        raise ValueError("Both trainers must still have linked identities in this club.")
    return viewers


def accept_challenge(
    opponent_id: int,
    *,
    club_id=None,
    guild_id=None,
    installation_id=None,
    expected_challenge_id=None,
    expected_viewers=None,
) -> tuple[dict, object]:
    opponent_id = int(opponent_id)
    with database_connection() as connection:
        challenge = connection.execute(
            """
            SELECT *
            FROM challenges
            WHERE
                opponent_id = ?
                AND status = 'pending'
            ORDER BY challenge_id DESC
            LIMIT 1
            """,
            (opponent_id,),
        ).fetchone()
    if challenge is None:
        raise ValueError("You do not have a pending challenge to accept.")
    if expected_challenge_id is not None and int(challenge["challenge_id"]) != int(expected_challenge_id):
        raise ValueError("The challenge changed. Please accept the current request.")
    _require_matching_origin(
        challenge,
        club_id=club_id,
        guild_id=guild_id,
        installation_id=installation_id,
    )
    challenger_id = int(challenge["challenger_id"])
    wager = int(challenge["wager"])
    from .scenario_notices import current_scenario_revision, require_current_scenario_revision, require_race_acknowledgements
    require_race_acknowledgements((challenger_id,opponent_id))
    scenario_revision = current_scenario_revision()
    if get_active_race_row(challenger_id):
        raise ValueError("The challenger is already in another race.")
    if get_active_race_row(opponent_id):
        raise ValueError("You are already in a race.")
    _require_race_ready(challenger_id)
    _require_race_ready(opponent_id)
    challenge_type = challenge["challenge_type"] or "race"
    if challenge_type in {"season", "season_tiebreak", "tournament"}:
        from .ura_league import validate_league_acceptance

        validate_league_acceptance(challenge)
    scouting_reports = None
    if challenge_type == "practice":
        surface = str(challenge["practice_surface"])
        venue = validate_racetrack(
            challenge["practice_venue"] or random_racetrack(surface),
            surface,
        )
        distance_meters = int(challenge["practice_distance"])
        distance_category = get_distance_category(distance_meters)
        #
        # Stat Thresholds stay randomized.
        #
        random_conditions = generate_race_conditions()
        conditions = RaceConditions(
            surface=surface,
            distance_category=distance_category,
            distance_meters=distance_meters,
            bonus_stats=random_conditions.bonus_stats,
            venue=venue,
        )
        race_state = create_race_state(
            challenger_id, opponent_id, conditions=conditions
        )
    elif challenge_type == "tournament":
        from .ura_league import prepare_tournament_race

        race_state, scouting_reports = prepare_tournament_race(challenge)
    else:
        race_state = create_race_state(challenger_id, opponent_id)
    now = utc_now_string()
    with database_connection() as connection:
        balances = lock_available_challenge_players(
            connection, challenger_id, opponent_id, allow_pending=True
        )
        require_current_scenario_revision(scenario_revision, connection=connection)
        if expected_viewers is not None:
            current_viewers = linked_race_viewers(
                club_id, (challenger_id, opponent_id), connection=connection
            )
            if current_viewers != expected_viewers:
                raise ValueError("A trainer's linked identity changed. Please try again.")
        for user_id in balances:
            if balances[user_id] < wager:
                raise InsufficientCaratsError(
                    "Both trainers must still be able "
                    "to afford the wager when accepted."
                )
        transition = connection.execute(
            "UPDATE challenges SET status = 'accepted', resolved_at = ? "
            "WHERE challenge_id = ? AND status = 'pending' "
            "AND (expires_at IS NULL OR expires_at > ?)",
            (now, int(challenge["challenge_id"]), now),
        )
        if transition.rowcount != 1:
            raise ValueError("This challenge is no longer pending or has expired.")
        cursor = connection.execute(
            """
            INSERT INTO races (
                challenge_id,
                player_one_id,
                player_two_id,
                wager,
                surface,
                venue,
                distance_category,
                distance_meters,
                race_data,
                status,
                started_at,
                club_id,
                guild_id,
                installation_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)
            """,
            (
                int(challenge["challenge_id"]),
                challenger_id,
                opponent_id,
                wager,
                race_state.conditions.surface,
                race_state.conditions.venue,
                race_state.conditions.distance_category,
                race_state.conditions.distance_meters,
                json.dumps(
                    race_state_to_dict(race_state),
                    ensure_ascii=False,
                ),
                now,
                challenge["club_id"],
                challenge["guild_id"],
                challenge["installation_id"],
            ),
        )
        race_id = cursor.lastrowid
        if challenge_type != "practice" and wager > 0:
            for user_id in (challenger_id, opponent_id):
                before = balances[user_id]
                after = before - wager
                connection.execute(
                    """
                    UPDATE players
                    SET
                        carats = ?,
                        updated_at = ?
                    WHERE user_id = ?
                    """,
                    (after, now, user_id),
                )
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
                        user_id,
                        -wager,
                        before,
                        after,
                        f"Race #{race_id} wager escrow",
                        "race_wager",
                        str(race_id),
                        now,
                    ),
                )
    return (
        {
            "race_id": race_id,
            "challenge_id": int(challenge["challenge_id"]),
            "player_one_id": challenger_id,
            "player_two_id": opponent_id,
            "wager": wager,
            "challenge_type": str(challenge_type),
            "league_month": challenge["league_month"],
            "league_series_id": challenge["league_series_id"],
            "league_game_number": challenge["league_game_number"],
            "league_challenger_game_number": challenge[
                "league_challenger_game_number"
            ],
            "league_opponent_game_number": challenge[
                "league_opponent_game_number"
            ],
            "scouting_reports": scouting_reports,
            "club_id": challenge["club_id"],
            "guild_id": challenge["guild_id"],
            "installation_id": challenge["installation_id"],
        },
        race_state,
    )


def save_race_state(
    race_id: int,
    race_state,
    status: str = "active",
) -> bool:
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE races
            SET
                race_data = ?,
                status = ?
            WHERE race_id = ? AND status IN ('preparing', 'active')
            """,
            (
                json.dumps(
                    race_state_to_dict(race_state),
                    ensure_ascii=False,
                ),
                status,
                int(race_id),
            ),
        )
        return cursor.rowcount == 1
