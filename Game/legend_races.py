import copy
import json
import os
import random
import uuid
from datetime import datetime, timezone

from gacha.gacha_banners import load_banners
from gacha.gacha_names import build_trainee_name_lookup
from app_core.time_utils import effective_data_date

from .attempt_reservations import (
    claim_attempt_session,
    complete_attempt_session,
    refund_attempt_session,
    reserve_attempts,
)
from .carat_balance import apply_carat_delta, lock_carat_balance
from .database import DATABASE_ENGINE, database_connection, utc_now_string
from .game_config import (
    BASE_MOOD_WEIGHTS,
    DAILY_LEGEND_ATTEMPTS_PER_DAY,
    DAILY_LEGEND_CLEAR_CARATS,
    DAILY_LEGEND_CLEAR_STAR_PIECES,
    DAILY_LEGEND_NORMAL_STAT_MULTIPLIER,
    DAILY_LEGEND_SECRET_STAT_MULTIPLIER,
    LEGEND_MATCHUP_FIRST_CLEAR_CARATS,
    LEGEND_MATCHUP_FIRST_CLEAR_STAR_PIECES,
    PUSH_ATTEMPT_STAMINA_COST,
)
from .held_items import HELD_ITEM_DEFINITIONS, get_held_items
from .race_engine import (
    RaceConditions,
    RaceState,
    RaceUma,
    add_public_event,
    add_wit_unique_event,
    calculate_pre_race_stats,
    get_distance_category,
    is_push_target_eligible,
    resolve_turn,
    roll_action_success,
    roll_late_start,
    roll_mood,
)
from .stats import (
    calculate_uma_stats,
    get_stat_bonus_percentages,
    load_raw_trainee_cards,
)
from .star_pieces import change_star_pieces
from .support_decks import deck_is_complete
from .titles import grant_title
from .unique_skills import (
    build_unique_skill_presentation,
    can_activate_unique_skill,
    get_unique_skill,
    set_held_unique_skill_ids,
)

LEGEND_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "Legend Data",
    "daily_legends.json",
)

APTITUDE_ORDER = ["G", "F", "E", "D", "C", "B", "A", "S"]


def calculate_legend_build_stats(card_data, stat_multiplier):
    """Apply the Legend difficulty multiplier and each stat's growth rate.

    Legend cards use their five-star base values.  The ordinary trainee rule
    still applies afterwards: a 15% Power growth turns a 120 Power base on
    Normal (10x) into ``120 * 10 * 1.15 == 1,380``.
    """
    bonuses = get_stat_bonus_percentages(card_data)
    values = list(card_data.get("five_star_stats", []))
    return {
        name: float(values[index] if index < len(values) else 0)
        * float(stat_multiplier)
        * (1.0 + float(bonuses.get(name, 0.0)) / 100.0)
        for index, name in enumerate(("speed", "stamina", "power", "guts", "wit"))
    }


def initialize_legend_tables():
    if DATABASE_ENGINE == "postgresql":
        return
    with database_connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS daily_legend_rotation (
                legend_date TEXT PRIMARY KEY,
                card_id INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_legend_progress (
                user_id INTEGER NOT NULL,
                legend_date TEXT NOT NULL,
                attempts_used INTEGER NOT NULL DEFAULT 0
                    CHECK (attempts_used >= 0),
                cleared INTEGER NOT NULL DEFAULT 0
                    CHECK (cleared IN (0, 1)),
                reward_claimed INTEGER NOT NULL DEFAULT 0
                    CHECK (reward_claimed IN (0, 1)),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, legend_date),
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS legend_matchup_clears (
                user_id INTEGER NOT NULL,
                legend_card_id INTEGER NOT NULL,
                challenger_char_id INTEGER NOT NULL,
                cleared_at TEXT NOT NULL,
                PRIMARY KEY (
                    user_id,
                    legend_card_id,
                    challenger_char_id
                ),
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );
            """)


def _today_key():
    return effective_data_date().isoformat()


def sync_daily_legend_config():
    """
    Add newly available trainee cards to the Daily Legend config.

    Automatically known card data is refreshed for existing entries, while
    manually configured Legend fields are never overwritten. New entries are
    disabled until their race conditions and aptitude boost are configured.
    """
    if os.path.isfile(LEGEND_CONFIG_PATH):
        with open(LEGEND_CONFIG_PATH, encoding="utf-8") as file:
            payload = json.load(file)
    else:
        payload = {"legends": []}
    if isinstance(payload, dict):
        legends = payload.get("legends", [])
    else:
        legends = payload
        payload = {"legends": legends}
    legends = [dict(entry) for entry in legends]
    existing_by_card_id = {
        int(entry["card_id"]): entry
        for entry in legends
        if entry.get("card_id") is not None
    }
    changed = False
    trainee_lookup = build_trainee_name_lookup()
    # Only sync cards that have actually entered the live trainee pool.
    # The raw character-card data can contain unreleased future trainees.
    now_timestamp = int(datetime.now(timezone.utc).timestamp())
    started_banners = [
        banner
        for banner in load_banners("trainee")
        if int(banner.get("start", 0) or 0) <= now_timestamp
    ]
    available_card_ids = set()
    if started_banners:
        latest_banner = max(
            started_banners,
            key=lambda banner: int(banner.get("start", 0) or 0),
        )
        for card_ids in latest_banner.get("lineup", {}).values():
            available_card_ids.update(int(card_id) for card_id in card_ids)
    for card_id in sorted(available_card_ids):
        card = trainee_lookup.get(card_id)
        if card is None:
            continue
        card_id = int(card_id)
        display_name = card.get("display_name")
        char_id = card.get("char_id")
        if char_id is not None:
            char_id = int(char_id)
        if card_id in existing_by_card_id:
            entry = existing_by_card_id[card_id]
            if entry.get("display_name") != display_name:
                entry["display_name"] = display_name
                changed = True
            if entry.get("char_id") != char_id:
                entry["char_id"] = char_id
                changed = True
            continue
        new_entry = {
            "card_id": card_id,
            "enabled": False,
            "race_name": None,
            "venue": None,
            "surface": None,
            "distance_meters": None,
            "aptitude_boost": None,
            "bonus_stats": [],
            "display_name": display_name,
            "char_id": char_id,
        }
        legends.append(new_entry)
        existing_by_card_id[card_id] = new_entry
        changed = True
    if changed or not os.path.isfile(LEGEND_CONFIG_PATH):
        os.makedirs(os.path.dirname(LEGEND_CONFIG_PATH), exist_ok=True)
        payload["legends"] = legends
        with open(LEGEND_CONFIG_PATH, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
            file.write("\n")
    return legends


def load_daily_legend_config():
    payload = sync_daily_legend_config()
    return [dict(entry) for entry in payload if entry.get("enabled", False)]


def get_daily_legend(date_key=None):
    initialize_legend_tables()
    date_key = str(date_key or _today_key())
    with database_connection() as connection:
        existing = connection.execute(
            """
            SELECT card_id
            FROM daily_legend_rotation
            WHERE legend_date = ?
            """,
            (date_key,),
        ).fetchone()
    config = load_daily_legend_config()
    by_card_id = {int(entry["card_id"]): entry for entry in config}
    if existing is not None:
        entry = by_card_id.get(int(existing["card_id"]))
        if entry is not None:
            return _hydrate_legend(entry, date_key)
    if not config:
        raise ValueError(
            "No Daily Legend opponents are configured in "
            "Legend Data/daily_legends.json."
        )
    with database_connection() as connection:
        previous = connection.execute(
            """
            SELECT card_id
            FROM daily_legend_rotation
            WHERE legend_date < ?
            ORDER BY legend_date DESC
            LIMIT 1
            """,
            (date_key,),
        ).fetchone()
    previous_card_id = int(previous["card_id"]) if previous is not None else None
    previous_char_id = None
    if previous_card_id is not None:
        previous_card = load_raw_trainee_cards().get(previous_card_id)
        if previous_card is not None:
            previous_char_id = int(previous_card.get("char_id", 0))
    raw_cards = load_raw_trainee_cards()
    choices = [
        entry
        for entry in config
        if int(raw_cards.get(int(entry["card_id"]), {}).get("char_id", 0))
        != previous_char_id
    ]
    if not choices:
        choices = config
    selected = random.choice(choices)
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO daily_legend_rotation (
                legend_date,
                card_id,
                created_at
            )
            VALUES (?, ?, ?)
            """,
            (date_key, int(selected["card_id"]), now),
        )
    return _hydrate_legend(selected, date_key)


def _hydrate_legend(entry, date_key):
    cards = load_raw_trainee_cards()
    card_id = int(entry["card_id"])
    card = cards.get(card_id)
    if card is None:
        raise ValueError(f"Configured Daily Legend card {card_id} does not exist.")
    name_lookup = build_trainee_name_lookup()
    display_name = name_lookup.get(card_id, {}).get(
        "display_name",
        card.get("name_en", f"Unknown Trainee ({card_id})"),
    )
    distance = int(entry["distance_meters"])
    return {
        **entry,
        "date": date_key,
        "card_id": card_id,
        "char_id": int(card.get("char_id", 0)),
        "display_name": display_name,
        "distance_category": get_distance_category(distance),
        "card_data": card,
    }


def get_legend_progress(user_id, date_key=None):
    initialize_legend_tables()
    user_id = int(user_id)
    date_key = str(date_key or _today_key())
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT attempts_used, cleared, reward_claimed
            FROM daily_legend_progress
            WHERE user_id = ? AND legend_date = ?
            """,
            (user_id, date_key),
        ).fetchone()
    attempts_used = int(row["attempts_used"]) if row else 0
    return {
        "attempts_used": attempts_used,
        "attempts_remaining": max(
            0,
            DAILY_LEGEND_ATTEMPTS_PER_DAY - attempts_used,
        ),
        "cleared": bool(row["cleared"]) if row else False,
        "reward_claimed": bool(row["reward_claimed"]) if row else False,
    }


def consume_legend_attempt(user_id, date_key=None, session_id=None, *, expected_scenario_revision=Ellipsis):
    initialize_legend_tables()
    user_id = int(user_id)
    date_key = str(date_key or _today_key())
    session_id = str(session_id or uuid.uuid4().hex)
    reserve_attempts(
        mode="legend",
        session_id=session_id,
        user_ids=[user_id],
        attempt_date=date_key,
        expected_scenario_revision=expected_scenario_revision,
    )
    return {
        **get_legend_progress(user_id, date_key),
        "session_id": session_id,
    }


def complete_legend_attempt(session_id):
    return complete_attempt_session(
        mode="legend",
        session_id=session_id,
    )


def refund_legend_attempt(session_id):
    return refund_attempt_session(
        mode="legend",
        session_id=session_id,
    )


def record_legend_victory(user_id, legend, encounter=None, *, session_id=None):
    initialize_legend_tables()
    user_id = int(user_id)
    date_key = str(legend["date"])
    legend_card_id = int(legend.get("card_id", 0) or 0)
    challenger_char_id = int(
        (encounter or {}).get("challenger_char_id", 0) or 0
    )
    now = utc_now_string()
    daily_carats = 0
    daily_star_pieces = 0
    matchup_carats = 0
    matchup_star_pieces = 0
    granted_title = None
    with database_connection() as connection:
        if session_id is not None:
            reservations = claim_attempt_session(
                connection, mode="legend", session_id=session_id,
            )
            if [(int(row["user_id"]), str(row["attempt_date"])) for row in reservations] != [(user_id, date_key)]:
                raise ValueError("Daily Legend attempt reservation missing or changed.")
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Player account does not exist.")
        progress = connection.execute(
            """
            SELECT reward_claimed
            FROM daily_legend_progress
            WHERE user_id = ? AND legend_date = ?
            """,
            (user_id, date_key),
        ).fetchone()
        already_claimed = bool(progress["reward_claimed"]) if progress else False
        if not already_claimed:
            transaction = connection.execute(
                """
                SELECT 1
                FROM carat_transactions
                WHERE
                    user_id = ?
                    AND reference_type = 'daily_legend_clear'
                    AND reference_id = ?
                """,
                (user_id, date_key),
            ).fetchone()
            if transaction is None:
                balances = apply_carat_delta(connection, user_id, DAILY_LEGEND_CLEAR_CARATS, now)
                if balances is None:
                    raise ValueError("Player account does not exist.")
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
                        DAILY_LEGEND_CLEAR_CARATS,
                        balance_before,
                        balance_after,
                        f"Daily Legend clear — {legend['display_name']}",
                        "daily_legend_clear",
                        date_key,
                        now,
                    ),
                )
                daily_carats = DAILY_LEGEND_CLEAR_CARATS
            piece_transaction = connection.execute(
                """
                SELECT 1
                FROM star_piece_transactions
                WHERE
                    user_id = ?
                    AND card_id = ?
                    AND reference_type = 'daily_legend_clear'
                    AND reference_id = ?
                """,
                (user_id, legend_card_id, date_key),
            ).fetchone()
            if piece_transaction is None:
                change_star_pieces(
                    connection,
                    user_id=user_id,
                    card_id=legend_card_id,
                    amount=DAILY_LEGEND_CLEAR_STAR_PIECES,
                    reason=f"Daily Legend clear — {legend['display_name']}",
                    reference_type="daily_legend_clear",
                    reference_id=date_key,
                    now=now,
                )
                daily_star_pieces = DAILY_LEGEND_CLEAR_STAR_PIECES

        matchup_eligible = bool(
            legend_card_id
            and challenger_char_id
            and encounter
            and encounter.get("title")
        )
        if matchup_eligible:
            first_clear = connection.execute(
                """
                INSERT OR IGNORE INTO legend_matchup_clears (
                    user_id,
                    legend_card_id,
                    challenger_char_id,
                    cleared_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    user_id,
                    legend_card_id,
                    challenger_char_id,
                    now,
                ),
            )
            if first_clear.rowcount:
                balances = apply_carat_delta(connection, user_id, LEGEND_MATCHUP_FIRST_CLEAR_CARATS, now)
                if balances is None:
                    raise ValueError("Player account does not exist.")
                balance_before, balance_after = balances
                reference_id = f"{legend_card_id}:{challenger_char_id}"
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
                        LEGEND_MATCHUP_FIRST_CLEAR_CARATS,
                        balance_before,
                        balance_after,
                        "Historical Legend matchup — "
                        f"{legend['display_name']}",
                        "legend_matchup_first_clear",
                        reference_id,
                        now,
                    ),
                )
                matchup_carats = LEGEND_MATCHUP_FIRST_CLEAR_CARATS
                change_star_pieces(
                    connection,
                    user_id=user_id,
                    card_id=legend_card_id,
                    amount=LEGEND_MATCHUP_FIRST_CLEAR_STAR_PIECES,
                    reason=(
                        "Secret Legend first clear — "
                        f"{legend['display_name']}"
                    ),
                    reference_type="legend_matchup_first_clear",
                    reference_id=reference_id,
                    now=now,
                )
                matchup_star_pieces = (
                    LEGEND_MATCHUP_FIRST_CLEAR_STAR_PIECES
                )
        connection.execute(
            """
            INSERT INTO daily_legend_progress (
                user_id,
                legend_date,
                attempts_used,
                cleared,
                reward_claimed,
                updated_at
            )
            VALUES (?, ?, 0, 1, 1, ?)
            ON CONFLICT (user_id, legend_date)
            DO UPDATE SET
                cleared = 1,
                reward_claimed = 1,
                updated_at = excluded.updated_at
            """,
            (user_id, date_key, now),
        )
        if encounter and encounter.get("title"):
            title = encounter["title"]
            already_owned = connection.execute(
                """
                SELECT 1
                FROM player_titles
                WHERE user_id = ? AND title_key = ?
                """,
                (user_id, title["key"]),
            ).fetchone()
            grant_title(
                user_id,
                title["key"],
                title["display_name"],
                title.get("image_filename"),
                title.get("unlock_requirement"),
                connection=connection,
            )
            if already_owned is None:
                granted_title = title["display_name"]
    total_carats = daily_carats + matchup_carats
    return {
        "reward_granted": bool(total_carats),
        "daily_reward_granted": bool(daily_carats),
        "matchup_reward_granted": bool(matchup_carats),
        "daily_carats": daily_carats,
        "daily_star_pieces": daily_star_pieces,
        "matchup_carats": matchup_carats,
        "matchup_star_pieces": matchup_star_pieces,
        "star_pieces": daily_star_pieces + matchup_star_pieces,
        "carats": total_carats,
        "title_granted": granted_title,
    }


def boost_legend_aptitude(grade):
    grade = str(grade or "G").upper()
    if grade not in APTITUDE_ORDER:
        return grade
    # Legend boosts repair weaker aptitudes but never create A -> S.
    if grade in {"A", "S"}:
        return grade
    index = APTITUDE_ORDER.index(grade)
    return APTITUDE_ORDER[min(index + 1, APTITUDE_ORDER.index("A"))]


def legend_card_aptitudes(card_data):
    raw = list(card_data.get("aptitude", []))
    keys = ("turf", "dirt", "sprint", "mile", "medium", "long")
    return {
        key: str(raw[index] if index < len(raw) else "G").upper()
        for index, key in enumerate(keys)
    }


def _make_dummy(real_uma, team_slot):
    dummy = copy.deepcopy(real_uma)
    dummy.team_slot = int(team_slot)
    dummy.display_name = "Inactive"
    dummy.finished = True
    dummy.finish_turn = None
    dummy.finish_position = None
    dummy.finish_fraction = None
    dummy.position = 0.0
    dummy.stamina_remaining = 0.0
    dummy._results_excluded = True
    return dummy


def _held_unique_skills(user_id, card_id):
    return tuple(
        str(definition.get("skill_id") or "").strip()
        for held_item in get_held_items(user_id, card_id)
        if (definition := HELD_ITEM_DEFINITIONS.get(held_item["item_key"], {})).get(
            "type"
        )
        == "raid_unique"
        and str(definition.get("skill_id") or "").strip()
    )


def build_daily_legend_state(
    user_id,
    team_slot,
    legend,
    *,
    secret_difficulty=False,
):
    team_slot = int(team_slot)
    calculated = calculate_uma_stats(user_id, team_slot)
    if calculated is None:
        raise ValueError("That team slot does not have an equipped trainee.")
    if not deck_is_complete(user_id, team_slot):
        raise ValueError(
            "That trainee needs all six support cards equipped "
            "before entering a Daily Legend Race."
        )
    player_card = load_raw_trainee_cards().get(int(calculated["trainee_card_id"]))
    if player_card is None:
        raise ValueError("Your selected trainee could not be found.")
    if int(player_card.get("char_id", 0)) == int(legend["char_id"]):
        raise ValueError(
            "You cannot use any version of the same Umamusume as today's Legend."
        )
    conditions = RaceConditions(
        surface=str(legend["surface"]).lower(),
        distance_category=str(legend["distance_category"]).lower(),
        distance_meters=int(legend["distance_meters"]),
        bonus_stats=list(legend.get("bonus_stats", [])),
        race_name=str(legend.get("race_name") or ""),
        venue=str(legend.get("venue") or ""),
    )
    mood_result = roll_mood(calculated["mood_distribution"])
    player_race = calculate_pre_race_stats(
        build_stats=calculated["exact_stats"],
        aptitudes=calculated["aptitudes"],
        mood_modifier=mood_result["stat_modifier"],
        conditions=conditions,
    )["race_stats"]
    player_late_start = roll_late_start(player_race["wit"])
    player_uma = RaceUma(
        owner_id=int(user_id),
        team_number=1,
        team_slot=1,
        trainee_card_id=int(calculated["trainee_card_id"]),
        display_name=calculated["display_name"],
        current_stars=int(calculated["current_stars"]),
        build_stats=copy.deepcopy(calculated["exact_stats"]),
        aptitudes=copy.deepcopy(calculated["aptitudes"]),
        mood=mood_result["mood"],
        mood_modifier=float(mood_result["stat_modifier"]),
        race_stats=copy.deepcopy(player_race),
        support_snapshot=copy.deepcopy(calculated["supports"]),
        stamina_maximum=float(player_race["stamina"]),
        stamina_remaining=float(player_race["stamina"]),
        late_start=bool(player_late_start["late_start"]),
    )
    held_skill_ids = _held_unique_skills(
        user_id,
        calculated["trainee_card_id"],
    )
    set_held_unique_skill_ids(player_uma, held_skill_ids)
    if "bullet_shot_player" in held_skill_ids:
        player_uma.late_start = player_uma.late_start or random.random() < min(
            0.75, float(player_late_start["chance"]) * 2.5
        )
        if random.random() < 0.12:
            player_uma.rushed_turns = 1
    npc_card = legend["card_data"]
    legend_multiplier = (
        DAILY_LEGEND_SECRET_STAT_MULTIPLIER
        if secret_difficulty
        else DAILY_LEGEND_NORMAL_STAT_MULTIPLIER
    )
    npc_build_stats = calculate_legend_build_stats(npc_card, legend_multiplier)
    npc_aptitudes = legend_card_aptitudes(npc_card)
    boost_key = str(legend.get("aptitude_boost", "")).lower()
    if boost_key in npc_aptitudes:
        npc_aptitudes[boost_key] = boost_legend_aptitude(npc_aptitudes[boost_key])
    npc_mood_result = roll_mood(BASE_MOOD_WEIGHTS)
    npc_mood = npc_mood_result["mood"]
    npc_mood_modifier = npc_mood_result["stat_modifier"]
    npc_race = calculate_pre_race_stats(
        build_stats=npc_build_stats,
        aptitudes=npc_aptitudes,
        mood_modifier=npc_mood_modifier,
        conditions=conditions,
    )["race_stats"]
    npc_late_start = roll_late_start(npc_race["wit"])
    npc_uma = RaceUma(
        owner_id=-int(legend["card_id"]),
        team_number=2,
        team_slot=1,
        trainee_card_id=int(legend["card_id"]),
        display_name=legend["display_name"],
        current_stars=5,
        build_stats=copy.deepcopy(npc_build_stats),
        aptitudes=copy.deepcopy(npc_aptitudes),
        mood=npc_mood,
        mood_modifier=npc_mood_modifier,
        race_stats=copy.deepcopy(npc_race),
        support_snapshot=[],
        stamina_maximum=float(npc_race["stamina"]),
        stamina_remaining=float(npc_race["stamina"]),
        late_start=bool(npc_late_start["late_start"]),
    )
    return RaceState(
        conditions=conditions,
        teams={
            1: [player_uma, _make_dummy(player_uma, 2), _make_dummy(player_uma, 3)],
            2: [npc_uma, _make_dummy(npc_uma, 2), _make_dummy(npc_uma, 3)],
        },
    )


def choose_legend_npc_action(state):
    npc = state.teams[2][0]
    player = state.teams[1][0]
    if npc.finished:
        return {"action_type": "finished"}
    if npc.stunned_turns > 0:
        return {"action_type": "recover"}
    stamina_ratio = (
        npc.stamina_remaining / npc.stamina_maximum if npc.stamina_maximum > 0 else 0.0
    )
    distance_remaining = max(
        0.0,
        float(state.conditions.distance_meters) - npc.position,
    )
    if stamina_ratio <= 0.18:
        return {"action_type": "recover"}
    if stamina_ratio <= 0.35 and distance_remaining > 250 and random.random() < 0.65:
        return {"action_type": "recover"}
    can_push = (
        state.turn_number > 1
        and npc.stamina_remaining >= PUSH_ATTEMPT_STAMINA_COST
        and is_push_target_eligible(
            attacker=npc,
            defender=player,
            turn_number=state.turn_number,
        )
    )
    if can_push:
        power_ratio = npc.race_stats["power"] / max(
            1.0,
            player.race_stats["guts"],
        )
        push_chance = 0.35
        if power_ratio >= 1.35:
            push_chance = 0.70
        elif power_ratio >= 1.10:
            push_chance = 0.52
        if random.random() < push_chance:
            return {
                "action_type": "push",
                "target_team": 1,
                "target_slot": 1,
            }
    return {"action_type": "run"}


def player_legend_unique_skill_available(state, skill_id=None):
    player = state.teams[1][0]
    held_skill_ids = tuple(getattr(player, "_held_unique_skill_ids", ()) or ())
    skill_id = skill_id or getattr(player, "_held_unique_skill_id", None)
    return bool(
        skill_id
        and (
            skill_id in held_skill_ids
            or skill_id == getattr(player, "_held_unique_skill_id", None)
        )
        and can_activate_unique_skill(
            skill_id,
            state,
            player,
            {"npc": False},
        )
    )


def resolve_daily_legend_turn(state, player_action):
    player_action = dict(player_action)
    player = state.teams[1][0]
    presentation = None
    boost = None
    failed_skill_name = None
    player._using_run_replacement = False
    if player_action.get("action_type") == "unique":
        skill_id = str(player_action.get("skill_id") or "").strip() or getattr(
            player, "_held_unique_skill_id", None
        )
        if not player_legend_unique_skill_available(state, skill_id):
            raise ValueError("That active unique skill is not available right now.")
        player_action = {"action_type": "run"}
        skill_roll = roll_action_success(
            player.race_stats["wit"],
            state=state,
            uma=player,
        )
        add_wit_unique_event(state, player, skill_roll)
        player._forced_run_check = skill_roll
        definition = get_unique_skill(skill_id)
        if definition.metadata.get("run_replacement"):
            player._using_run_replacement = True
        if skill_roll["succeeded"]:
            stat_multiplier = float(definition.metadata.get("stat_multiplier", 1.0))
            stamina_multiplier = float(
                definition.metadata.get("stamina_multiplier", 1.0)
            )
            before_stamina = float(player.stamina_remaining)
            for stat_name in ("speed", "power", "guts"):
                player.race_stats[stat_name] *= stat_multiplier
            boost = (
                stat_multiplier,
                stamina_multiplier,
                before_stamina,
                skill_id,
            )
            if not getattr(player, "_run_replacement_presented", False):
                presentation = build_unique_skill_presentation(
                    skill_id,
                    player.display_name,
                )
                if definition.metadata.get("run_replacement"):
                    player._run_replacement_presented = True
        else:
            failed_skill_name = get_unique_skill(skill_id).name
    npc_action = choose_legend_npc_action(state)
    team_one_actions = {
        1: player_action,
        2: {"action_type": "finished"},
        3: {"action_type": "finished"},
    }
    team_two_actions = {
        1: npc_action,
        2: {"action_type": "finished"},
        3: {"action_type": "finished"},
    }
    try:
        resolved_state = resolve_turn(
            state,
            team_one_actions,
            team_two_actions,
        )
    finally:
        if boost is not None:
            stat_multiplier = boost[0]
            for stat_name in ("speed", "power", "guts"):
                player.race_stats[stat_name] /= stat_multiplier
    if boost is not None:
        _, stamina_multiplier, before_stamina, skill_id = boost
        normal_spent = max(0.0, before_stamina - player.stamina_remaining)
        player.stamina_remaining = max(
            0.0,
            player.stamina_remaining
            - normal_spent * max(0.0, stamina_multiplier - 1.0),
        )
        add_public_event(
            state,
            f"{player.display_name} unleashed {get_unique_skill(skill_id).name}!",
        )
    elif failed_skill_name:
        add_public_event(
            state,
            f"{player.display_name} failed to activate {failed_skill_name}.",
        )
    presentations = [presentation] if presentation else []
    presentations.extend(state.skill_presentations)
    return resolved_state, npc_action, presentations
