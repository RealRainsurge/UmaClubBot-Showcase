from __future__ import annotations

import json
import random
from calendar import monthrange
from datetime import timedelta
from pathlib import Path

from app_core.time_utils import data_day_start, effective_data_date

from .attempt_reservations import (
    claim_attempt_session,
    complete_attempt_session,
    refund_attempt_session,
    reserve_attempts,
)
from .carat_balance import apply_carat_delta, lock_carat_balance
from .database import database_connection, utc_now_string
from .game_config import (
    BASE_MOOD_WEIGHTS,
    MOOD_STAT_MODIFIERS,
    RAID_PRACTICE_LEGEND_STAT_MULTIPLIER,
)
from .legend_races import (
    boost_legend_aptitude,
    legend_card_aptitudes,
    load_daily_legend_config,
)
from .held_items import HELD_ITEM_DEFINITIONS, get_held_items
from .race_engine import (
    RaceConditions,
    RaceState,
    RaceUma,
    add_public_event,
    add_wit_unique_event,
    calculate_pre_race_stats,
    is_push_target_eligible,
    resolve_turn,
    roll_action_success,
    roll_late_start,
)
from .stats import calculate_uma_stats, load_raw_trainee_cards, roll_mood
from .support_decks import deck_is_complete
from .unique_skills import (
    build_unique_skill_presentation,
    can_activate_unique_skill,
    get_unique_skill,
    set_held_unique_skill_ids,
)

BOSS_DIR = Path(__file__).resolve().parent.parent / "Raid Bosses"
WORLD_BOSS_DIR = Path(__file__).resolve().parent.parent / "World Bosses"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

RAID_CLEAR_CARATS = 1800
RAID_FIRST_CLEAR_BONUS = 4200
WORLD_BOSS_CLEAR_CARATS = 15000
WORLD_BOSS_FIRST_CLEAR_BONUS = 45000
RAID_LOBBY_SECONDS = 600
RAID_START_CONFIRM_SECONDS = 60

ACTIVE_RAID_LOBBIES = {}
ACTIVE_RAID_RACES = {}


def raid_day_available():
    return True


def world_boss_day_available():
    return effective_data_date().day > 28


def raid_date_key():
    return effective_data_date().isoformat()


def raid_week_key():
    data_date = effective_data_date()
    if data_date.day > 28:
        return None
    return (
        f"{data_date.year:04d}-{data_date.month:02d}-W{((data_date.day - 1) // 7) + 1}"
    )


def load_bosses():
    return _load_boss_directory(BOSS_DIR)


def load_world_bosses():
    return _load_boss_directory(WORLD_BOSS_DIR)


def _load_boss_directory(directory):
    bosses = {}
    for path in directory.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            bosses[data["boss_id"]] = data
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return bosses


def get_weekly_boss():
    week_key = raid_week_key()
    if week_key is None:
        return None
    bosses = load_bosses()
    if not bosses:
        raise ValueError("No Raid Bosses are configured.")
    with database_connection() as connection:
        row = connection.execute(
            "SELECT boss_id FROM raid_rotation WHERE week_key = ?",
            (week_key,),
        ).fetchone()
        if row and row["boss_id"] in bosses:
            return bosses[row["boss_id"]]
        previous = connection.execute(
            """
            SELECT boss_id
            FROM raid_rotation
            WHERE week_key < ?
            ORDER BY week_key DESC
            LIMIT 1
            """,
            (week_key,),
        ).fetchone()
        choices = [
            boss_id
            for boss_id in bosses
            if previous is None or boss_id != previous["boss_id"]
        ] or list(bosses)
        boss_id = random.choice(choices)
        connection.execute(
            """
            INSERT OR REPLACE INTO raid_rotation (
                week_key,
                boss_id,
                created_at
            )
            VALUES (?, ?, ?)
            """,
            (week_key, boss_id, utc_now_string()),
        )
    return bosses[boss_id]


def world_boss_month_key():
    data_date = effective_data_date()
    return f"{data_date.year:04d}-{data_date.month:02d}"


def get_monthly_world_boss():
    bosses = load_world_bosses()
    if not bosses:
        raise ValueError("No Monthly World Bosses are configured.")
    month_key = world_boss_month_key()
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT boss_id
            FROM world_boss_rotation
            WHERE month_key = ?
            """,
            (month_key,),
        ).fetchone()
        if row and row["boss_id"] in bosses:
            return bosses[row["boss_id"]]
        previous = connection.execute(
            """
            SELECT boss_id
            FROM world_boss_rotation
            WHERE month_key < ?
            ORDER BY month_key DESC
            LIMIT 1
            """,
            (month_key,),
        ).fetchone()
        choices = [
            boss_id
            for boss_id in bosses
            if previous is None or boss_id != previous["boss_id"]
        ] or list(bosses)
        boss_id = random.choice(choices)
        connection.execute(
            """
            INSERT OR REPLACE INTO world_boss_rotation (
                month_key,
                boss_id,
                created_at
            )
            VALUES (?, ?, ?)
            """,
            (month_key, boss_id, utc_now_string()),
        )
    return bosses[boss_id]


def get_current_raid_boss():
    if world_boss_day_available():
        return get_monthly_world_boss()
    return get_weekly_boss()


def is_world_boss(boss):
    return str(boss.get("encounter_type") or "").lower() == "world_boss"


def raid_mode_label(boss):
    return "Monthly World Boss" if is_world_boss(boss) else "Weekly Raid Boss"


def raid_party_size(boss):
    return int(boss.get("party_size") or (5 if is_world_boss(boss) else 3))


def raid_clear_carats(boss):
    default = WORLD_BOSS_CLEAR_CARATS if is_world_boss(boss) else RAID_CLEAR_CARATS
    return int(boss.get("rewards", {}).get("clear_carats", default))


def raid_first_clear_bonus(boss):
    default = (
        WORLD_BOSS_FIRST_CLEAR_BONUS
        if is_world_boss(boss)
        else RAID_FIRST_CLEAR_BONUS
    )
    return int(boss.get("rewards", {}).get("first_clear_bonus", default))


def raid_expiry_timestamp(boss):
    data_date = effective_data_date()
    if is_world_boss(boss):
        final_day = monthrange(data_date.year, data_date.month)[1]
        expiry_date = data_date.replace(day=final_day) + timedelta(days=1)
    else:
        week_number = ((data_date.day - 1) // 7) + 1
        final_day = min(28, week_number * 7)
        expiry_date = data_date.replace(day=final_day) + timedelta(days=1)
    return int(data_day_start(expiry_date).timestamp())


def raid_boss_image_path(boss):
    filename = str(boss.get("artwork") or f"{boss.get('display_name', '')}.png").strip()
    candidates = (
        PROJECT_ROOT / "Discord Bot" / "Raid Boss Assets" / filename,
        PROJECT_ROOT / "Discord Bot" / "World Boss Assets" / filename,
        PROJECT_ROOT / "Assets" / "Raid Bosses" / filename,
        PROJECT_ROOT / "Assets" / "World Bosses" / filename,
    )
    return next((path for path in candidates if path.is_file()), None)


def get_attempts_used(user_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT attempts_used
            FROM raid_attempts
            WHERE user_id = ? AND raid_date = ?
            """,
            (int(user_id), raid_date_key()),
        ).fetchone()
    return int(row["attempts_used"]) if row else 0


def reserve_raid_attempts(session_id, participants, *, expected_scenario_revision=Ellipsis):
    reserve_attempts(
        mode="raid",
        session_id=session_id,
        user_ids=[participant["user_id"] for participant in participants],
        attempt_date=raid_date_key(),
        expected_scenario_revision=expected_scenario_revision,
    )


def complete_raid_attempts(session_id):
    return complete_attempt_session(mode="raid", session_id=session_id)


def refund_raid_attempts(session_id):
    return refund_attempt_session(mode="raid", session_id=session_id)


def _character_id(card_id):
    data = load_raw_trainee_cards().get(int(card_id), {})
    return int(data.get("char_id", data.get("chara_id", 0)) or 0)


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


def build_player(user_id, team_slot, race_slot, conditions):
    calculated = calculate_uma_stats(user_id, team_slot)
    if not calculated:
        raise ValueError("That team slot is empty.")
    if not deck_is_complete(user_id, team_slot):
        raise ValueError("Every Raid entrant needs all six support cards equipped.")
    mood = roll_mood(calculated["mood_distribution"])
    race_stats = calculate_pre_race_stats(
        calculated["exact_stats"],
        calculated["aptitudes"],
        mood["stat_modifier"],
        conditions,
    )["race_stats"]
    late_start_result = roll_late_start(race_stats["wit"])
    skill_ids = _held_unique_skills(
        user_id,
        calculated["trainee_card_id"],
    )
    late_start = bool(late_start_result["late_start"])
    if "bullet_shot_player" in skill_ids:
        late_start = late_start or random.random() < min(
            0.75,
            float(late_start_result["chance"]) * 2.5,
        )
    uma = RaceUma(
        owner_id=int(user_id),
        team_number=1,
        team_slot=int(race_slot),
        trainee_card_id=int(calculated["trainee_card_id"]),
        display_name=calculated["display_name"],
        current_stars=int(calculated["current_stars"]),
        build_stats=dict(calculated["exact_stats"]),
        aptitudes=dict(calculated["aptitudes"]),
        mood=mood["mood"],
        mood_modifier=float(mood["stat_modifier"]),
        race_stats=dict(race_stats),
        support_snapshot=list(calculated["supports"]),
        stamina_maximum=float(race_stats["stamina"]),
        stamina_remaining=float(race_stats["stamina"]),
        late_start=late_start,
    )
    set_held_unique_skill_ids(uma, skill_ids)
    if "bullet_shot_player" in skill_ids and random.random() < 0.12:
        uma.rushed_turns = 1
    return uma


RAID_PRACTICE_APTITUDE_GRADES = {"S", "A", "B"}


def _raid_practice_legend_candidates(
    conditions,
    excluded_character_ids,
):
    cards = load_raw_trainee_cards()
    candidates = []

    surface = str(conditions.surface).lower()
    distance_category = str(conditions.distance_category).lower()

    for legend in load_daily_legend_config():
        if not legend.get("enabled"):
            continue

        card_id = int(legend["card_id"])
        card = cards.get(card_id)
        if card is None:
            continue

        character_id = int(
            legend.get("char_id")
            or card.get("char_id")
            or card.get("chara_id")
            or 0
        )
        if not character_id or character_id in excluded_character_ids:
            continue

        aptitudes = legend_card_aptitudes(card)
        boost_key = str(
            legend.get("aptitude_boost") or ""
        ).lower()

        if boost_key in aptitudes:
            aptitudes[boost_key] = boost_legend_aptitude(
                aptitudes[boost_key]
            )

        if aptitudes.get(surface) not in RAID_PRACTICE_APTITUDE_GRADES:
            continue
        if (
            aptitudes.get(distance_category)
            not in RAID_PRACTICE_APTITUDE_GRADES
        ):
            continue

        candidates.append(
            {
                "legend": legend,
                "card": card,
                "card_id": card_id,
                "character_id": character_id,
                "aptitudes": aptitudes,
            }
        )

    return candidates


def _build_raid_practice_legend(
    candidate,
    race_slot,
    conditions,
):
    legend = candidate["legend"]
    card = candidate["card"]
    card_id = candidate["card_id"]
    aptitudes = candidate["aptitudes"]

    build_stats = {
        stat_name: (
            float(stat_value)
            * RAID_PRACTICE_LEGEND_STAT_MULTIPLIER
        )
        for stat_name, stat_value in zip(
            ("speed", "stamina", "power", "guts", "wit"),
            card["five_star_stats"],
        )
    }

    mood = roll_mood(BASE_MOOD_WEIGHTS)
    race_stats = calculate_pre_race_stats(
        build_stats=build_stats,
        aptitudes=aptitudes,
        mood_modifier=mood["stat_modifier"],
        conditions=conditions,
    )["race_stats"]
    late_start = roll_late_start(race_stats["wit"])

    uma = RaceUma(
        owner_id=-card_id,
        team_number=1,
        team_slot=int(race_slot),
        trainee_card_id=card_id,
        display_name=str(legend["display_name"]),
        current_stars=5,
        build_stats=dict(build_stats),
        aptitudes=dict(aptitudes),
        mood=mood["mood"],
        mood_modifier=float(mood["stat_modifier"]),
        race_stats=dict(race_stats),
        support_snapshot=[],
        stamina_maximum=float(race_stats["stamina"]),
        stamina_remaining=float(race_stats["stamina"]),
        late_start=bool(late_start["late_start"]),
    )
    uma._raid_practice_legend = True
    uma._trainer_name = "Tracen Academy"
    return uma


def build_raid_practice_legends(
    amount,
    starting_slot,
    conditions,
    excluded_character_ids,
):
    selected = []
    excluded_character_ids = set(excluded_character_ids)

    for race_slot in range(
        int(starting_slot),
        int(starting_slot) + int(amount),
    ):
        candidates = _raid_practice_legend_candidates(
            conditions,
            excluded_character_ids,
        )
        if not candidates:
            raise ValueError(
                "There are not enough distinct Daily Legends with "
                "at least B aptitude in this Raid's surface and distance."
            )

        candidate = random.choice(candidates)
        excluded_character_ids.add(candidate["character_id"])
        selected.append(
            _build_raid_practice_legend(
                candidate,
                race_slot,
                conditions,
            )
        )

    return selected


def choose_raid_practice_legend_action(state, uma):
    if uma.finished:
        return {"action_type": "finished"}

    if uma.stunned_turns > 0:
        return {"action_type": "recover"}

    stamina_ratio = (
        uma.stamina_remaining / uma.stamina_maximum
        if uma.stamina_maximum > 0
        else 0.0
    )
    distance_remaining = max(
        0.0,
        float(state.conditions.distance_meters) - uma.position,
    )

    if stamina_ratio <= 0.18:
        return {"action_type": "recover"}

    if (
        stamina_ratio <= 0.35
        and distance_remaining > 250
        and random.random() < 0.65
    ):
        return {"action_type": "recover"}

    return {"action_type": "run"}


def boss_uma(boss, conditions):
    race_stats = calculate_pre_race_stats(
        boss["stats"],
        boss["aptitudes"],
        MOOD_STAT_MODIFIERS["great"],
        conditions,
    )["race_stats"]
    base_late_start = roll_late_start(race_stats["wit"])
    late_start = bool(base_late_start["late_start"]) or random.random() < min(
        0.9,
        float(base_late_start["chance"]) * 3,
    )
    uma = RaceUma(
        owner_id=-1,
        team_number=2,
        team_slot=1,
        trainee_card_id=-100,
        display_name=boss["display_name"],
        current_stars=5,
        build_stats=dict(boss["stats"]),
        aptitudes=dict(boss["aptitudes"]),
        mood="great",
        mood_modifier=MOOD_STAT_MODIFIERS["great"],
        race_stats=dict(race_stats),
        support_snapshot=[],
        stamina_maximum=float(race_stats["stamina"]),
        stamina_remaining=float(race_stats["stamina"]),
        late_start=late_start,
    )
    uma._boss_unique_skill_id = str(
        boss.get("unique_skill", {}).get("skill_id") or ""
    ).strip() or None
    return uma


def _dummy(team_slot):
    uma = RaceUma(
        owner_id=-1,
        team_number=2,
        team_slot=team_slot,
        trainee_card_id=-100 - team_slot,
        display_name="Raid Placeholder",
        current_stars=1,
        build_stats={
            stat: 1.0 for stat in ("speed", "stamina", "power", "guts", "wit")
        },
        aptitudes={
            aptitude: "G"
            for aptitude in ("turf", "dirt", "sprint", "mile", "medium", "long")
        },
        mood="normal",
        mood_modifier=0.0,
        race_stats={stat: 1.0 for stat in ("speed", "stamina", "power", "guts", "wit")},
        support_snapshot=[],
        stamina_maximum=1.0,
        stamina_remaining=1.0,
        finished=True,
        finish_turn=0,
    )
    uma._results_excluded = True
    return uma


def build_raid_state(
    participants,
    boss,
    *,
    practice_mode=False,
):
    race = boss["race"]
    party_size = raid_party_size(boss)

    if len(participants) > party_size:
        raise ValueError("That Raid party has too many participants.")

    if not practice_mode and len(participants) != party_size:
        raise ValueError(
            f"A normal {raid_mode_label(boss)} requires "
            f"exactly {party_size} trainers."
        )

    conditions = RaceConditions(
        surface=race["surface"],
        distance_meters=int(race["distance_meters"]),
        distance_category=race.get("distance_category", "medium"),
        bonus_stats=list(race.get("bonus_stats", [])),
        race_name=str(race.get("name") or ""),
        venue=str(race.get("venue") or ""),
    )

    team = []
    seen_characters = set()

    for race_slot, participant in enumerate(participants, 1):
        uma = build_player(
            participant["user_id"],
            participant["team_slot"],
            race_slot,
            conditions,
        )
        character_id = _character_id(uma.trainee_card_id)

        if character_id in seen_characters:
            raise ValueError(
                "Two Raid participants cannot use the same Umamusume, "
                "even different versions."
            )

        seen_characters.add(character_id)
        team.append(uma)

    if practice_mode and len(team) < party_size:
        replacements = build_raid_practice_legends(
            amount=party_size - len(team),
            starting_slot=len(team) + 1,
            conditions=conditions,
            excluded_character_ids=seen_characters,
        )
        team.extend(replacements)

    raid_boss = boss_uma(boss, conditions)

    state = RaceState(
        conditions=conditions,
        teams={
            1: team,
            2: [raid_boss]
            + [
                _dummy(team_slot)
                for team_slot in range(2, party_size + 1)
            ],
        },
    )

    for uma in team + [raid_boss]:
        if uma.late_start:
            add_public_event(
                state,
                f"{uma.display_name} had a Late Start.",
            )
        if uma.rushed_turns:
            add_public_event(
                state,
                f"{uma.display_name} began the race Rushed!",
            )

    if (
        boss["boss_id"] == "dicta_striker"
        and random.random() < 0.35
    ):
        raid_boss.rushed_turns = 1
        add_public_event(
            state,
            f"{raid_boss.display_name} began the race Rushed!",
        )

    return state


def choose_boss_action(state, boss):
    boss_racer = state.teams[2][0]
    distance = float(state.conditions.distance_meters)
    remaining = max(0.0, distance - boss_racer.position)
    profile = boss.get("ai_profile", {})
    skill_id = boss.get("unique_skill", {}).get("skill_id")
    if boss.get("boss_id") == "secretariat":
        return {"action_type": "unique", "skill_id": skill_id}
    if (
        skill_id
        and can_activate_unique_skill(skill_id, state, boss_racer, {"npc": True})
    ):
        return {"action_type": "unique", "skill_id": skill_id}
    opponents = [racer for racer in state.teams[1] if not racer.finished]
    if boss.get("boss_id") == "obey_your_master":
        passive_active = int(
            getattr(boss_racer, "_obey_active_turns", 0)
        ) > 0
        eligible = [
            racer
            for racer in opponents
            if is_push_target_eligible(
                attacker=boss_racer,
                defender=racer,
                turn_number=state.turn_number,
            )
        ]
        if passive_active:
            if eligible and random.random() < float(
                profile.get("push_weight", 0.25)
            ):
                target = max(
                    eligible,
                    key=lambda racer: (
                        sum(float(value) for value in racer.race_stats.values()),
                        racer.position,
                    ),
                )
                return {
                    "action_type": "push",
                    "target_team": 1,
                    "target_slot": target.team_slot,
                }
            return {"action_type": "run"}
        stamina_ratio = (
            boss_racer.stamina_remaining / boss_racer.stamina_maximum
            if boss_racer.stamina_maximum > 0
            else 0.0
        )
        if (
            boss_racer.position < distance * 0.45
            and stamina_ratio < float(profile.get("recover_when_leading", 0.45))
        ):
            return {"action_type": "recover"}
        return {"action_type": "run"}
    if boss.get("boss_id") == "haiseiko":
        duel_phase_start = distance * 0.65
        if boss_racer.position >= duel_phase_start:
            # Her passive only triggers through a successful Run-vs-Run Duel.
            # Once its early Duel phase begins, she never gives up that chance
            # for a Push or an ordinary Recover action.
            return {"action_type": "run"}
    if boss.get("boss_id") == "tokino_minoru":
        stamina_ratio = (
            boss_racer.stamina_remaining / boss_racer.stamina_maximum
            if boss_racer.stamina_maximum > 0
            else 0.0
        )
        if not getattr(boss_racer, "_perfect_active", False) and stamina_ratio < float(
            profile.get("recover_below", 0.30)
        ):
            return {"action_type": "recover"}
        return {"action_type": "run"}
    if boss.get("boss_id") == "eclipse":
        return {"action_type": "run"}
    leading_position = max(
        (racer.position for racer in opponents),
        default=0.0,
    )
    is_first = boss_racer.position >= leading_position
    if (
        is_first
        and remaining > max(80.0, distance * 0.06)
        and boss_racer.stamina_remaining
        < boss_racer.stamina_maximum * float(profile.get("recover_when_leading", 0.82))
    ):
        return {"action_type": "recover"}
    eligible = [
        racer
        for racer in opponents
        if is_push_target_eligible(
            attacker=boss_racer,
            defender=racer,
            turn_number=state.turn_number,
        )
    ]
    if eligible:
        target = max(eligible, key=lambda racer: racer.position)
        confidence = boss_racer.race_stats["power"] / max(
            1.0,
            boss_racer.race_stats["power"] + target.race_stats["power"],
        )
        if confidence >= float(
            profile.get("push_confidence_required", 0.78)
        ) and random.random() < float(profile.get("push_weight", 0.35)):
            return {
                "action_type": "push",
                "target_team": 1,
                "target_slot": target.team_slot,
            }
    if boss_racer.stamina_remaining < boss_racer.stamina_maximum * 0.22:
        return {"action_type": "recover"}
    return {"action_type": "run"}


def player_unique_skill_available(state, team_slot, skill_id=None):
    uma = state.teams[1][int(team_slot) - 1]
    skill_ids = tuple(getattr(uma, "_held_unique_skill_ids", ()) or ())
    skill_id = skill_id or getattr(uma, "_held_unique_skill_id", None)
    return bool(
        skill_id
        and (
            skill_id in skill_ids
            or skill_id == getattr(uma, "_held_unique_skill_id", None)
        )
        and can_activate_unique_skill(skill_id, state, uma, {"npc": False})
    )


def _world_boss_race_call(state, boss, key, line):
    if not is_world_boss(boss):
        return
    used = set(getattr(state, "_world_boss_race_calls", set()))
    if key in used:
        return
    used.add(key)
    state._world_boss_race_calls = used
    add_public_event(
        state,
        f"🎙️ Narrator: “{line}”",
        category="other",
    )
    state.skill_presentations.append(
        {
            "title": "Race Call",
            "description": f"*“{line}”*",
            "color": int(boss.get("visual_theme", {}).get("color", 15105570)),
            "rapid": True,
            "delay": 0.18,
        }
    )


def _add_world_boss_narration(state, boss):
    if not is_world_boss(boss):
        return
    boss_racer = state.teams[2][0]
    opponents = [
        racer
        for racer in state.teams[1]
        if not getattr(racer, "_results_excluded", False)
    ]
    opponent_lead = max(
        (float(racer.position) for racer in opponents),
        default=0.0,
    )
    race_distance = float(state.conditions.distance_meters)
    boss_id = str(boss.get("boss_id") or "")

    if boss_id == "tokino_minoru":
        if getattr(boss_racer, "_perfect_active", False):
            _world_boss_race_call(
                state,
                boss,
                "phantom_acceleration",
                "The Phantom Horse has found a path no clock can follow!",
            )
        if (
            float(boss_racer.position) >= opponent_lead
            and float(boss_racer.position) >= race_distance * 0.75
        ):
            _world_boss_race_call(
                state,
                boss,
                "phantom_derby_stretch",
                f"Into the Derby stretch—{boss_racer.display_name} is "
                "running beyond time!",
            )
        return

    if boss_id == "secretariat":
        if getattr(boss_racer, "_run_replacement_presented", False):
            _world_boss_race_call(
                state,
                boss,
                "tremendous_machine",
                "Secretariat is moving like a tremendous machine!",
            )
        if (
            float(boss_racer.position) >= race_distance * 0.50
            and float(boss_racer.position) >= opponent_lead
        ):
            _world_boss_race_call(
                state,
                boss,
                "belmont_clock",
                "The clock is no longer measuring the race—it is measuring Secretariat!",
            )
        if float(boss_racer.position) - opponent_lead >= 31.0 * 24.0:
            _world_boss_race_call(
                state,
                boss,
                "thirty_one_lengths",
                "Secretariat has opened thirty-one lengths on the field—and she is still drawing away!",
            )
        return

    if boss_id == "eclipse":
        mark_count = len(getattr(boss_racer, "_rest_nowhere_marks", set()))
        if mark_count >= 1:
            _world_boss_race_call(
                state,
                boss,
                "first_nowhere_mark",
                "One challenger has fallen into Nowhere. Eclipse is drawing the race into darkness!",
            )
        if mark_count >= 3:
            _world_boss_race_call(
                state,
                boss,
                "field_nowhere",
                "Eclipse first—the rest are disappearing into Nowhere!",
            )


def resolve_raid_turn(state, boss, player_actions):
    normalized_player_actions = {
        int(slot): dict(action) for slot, action in player_actions.items()
    }

    # Empty Raid Practice positions are AI-controlled Daily Legends. Fill
    # their actions here as a final safeguard so direct resolver calls and
    # Discord-session calls always submit every team slot.
    for racer in state.teams[1]:
        team_slot = int(racer.team_slot)
        if team_slot in normalized_player_actions:
            continue
        if getattr(racer, "_raid_practice_legend", False):
            normalized_player_actions[team_slot] = (
                choose_raid_practice_legend_action(state, racer)
            )

    expected_player_slots = {
        int(racer.team_slot) for racer in state.teams[1]
    }
    submitted_player_slots = set(normalized_player_actions)
    missing_player_slots = expected_player_slots - submitted_player_slots
    unexpected_player_slots = submitted_player_slots - expected_player_slots
    if missing_player_slots or unexpected_player_slots:
        details = []
        if missing_player_slots:
            details.append(
                "missing "
                + ", ".join(
                    str(slot) for slot in sorted(missing_player_slots)
                )
            )
        if unexpected_player_slots:
            details.append(
                "unexpected "
                + ", ".join(
                    str(slot) for slot in sorted(unexpected_player_slots)
                )
            )
        raise ValueError(
            "Raid actions did not match the player team slots ("
            + "; ".join(details)
            + ")."
        )

    presentations = []
    boosts = []
    failed_skills = []
    for racer in [
        *state.teams[1],
        state.teams[2][0],
    ]:
        racer._using_run_replacement = False
    for team_slot, action in normalized_player_actions.items():
        if action.get("action_type") != "unique":
            continue
        uma = state.teams[1][team_slot - 1]
        skill_id = str(action.get("skill_id") or "").strip() or getattr(
            uma, "_held_unique_skill_id", None
        )
        if not player_unique_skill_available(state, team_slot, skill_id):
            raise ValueError("That trainee has no available active unique skill.")
        if not can_activate_unique_skill(skill_id, state, uma, {"npc": False}):
            raise ValueError("That unique skill cannot be activated right now.")
        success = roll_action_success(
            uma.race_stats["wit"],
            state=state,
            uma=uma,
        )
        add_wit_unique_event(state, uma, success)
        normalized_player_actions[team_slot] = {"action_type": "run"}
        uma._forced_run_check = success
        definition = get_unique_skill(skill_id)
        if definition.metadata.get("run_replacement"):
            uma._using_run_replacement = True
        multiplier = float(definition.metadata.get("stat_multiplier", 1.0))
        stamina_multiplier = float(definition.metadata.get("stamina_multiplier", 1.0))
        before_stamina = float(uma.stamina_remaining)
        for stat in ("speed", "power", "guts"):
            uma.race_stats[stat] *= multiplier
        boosts.append((uma, multiplier, stamina_multiplier, before_stamina, skill_id))
        if not success["succeeded"]:
            failed_skills.append((uma.display_name, get_unique_skill(skill_id).name))
            continue
        if not getattr(uma, "_run_replacement_presented", False):
            presentations.append(
                build_unique_skill_presentation(skill_id, uma.display_name)
            )
            if definition.metadata.get("run_replacement"):
                uma._run_replacement_presented = True
    boss_action = choose_boss_action(state, boss)
    boss_racer = state.teams[2][0]
    if boss_action.get("action_type") == "unique":
        skill_id = str(boss_action.get("skill_id") or "bullet_shot")
        definition = get_unique_skill(skill_id)
        if definition.metadata.get("run_replacement"):
            boss_racer._using_run_replacement = True
        multiplier = float(definition.metadata.get("stat_multiplier", 1.0))
        stamina_multiplier = float(definition.metadata.get("stamina_multiplier", 1.0))
        before_stamina = float(boss_racer.stamina_remaining)
        for stat in ("speed", "power", "guts"):
            boss_racer.race_stats[stat] *= multiplier
        boosts.append(
            (
                boss_racer,
                multiplier,
                stamina_multiplier,
                before_stamina,
                skill_id,
            )
        )
        if not getattr(boss_racer, "_run_replacement_presented", False):
            presentations.append(
                build_unique_skill_presentation(skill_id, boss_racer.display_name)
            )
            if definition.metadata.get("run_replacement"):
                boss_racer._run_replacement_presented = True
        boss_racer._forced_run_check = {
            "succeeded": True,
            "failure_chance": 0.0,
            "success_chance": 1.0,
            "roll": 1.0,
        }
        boss_action = {"action_type": "run"}
    try:
        boss_team_actions = {
            racer.team_slot: (
                boss_action
                if racer.team_slot == boss_racer.team_slot
                else {"action_type": "finished"}
            )
            for racer in state.teams[2]
        }
        resolve_turn(
            state,
            normalized_player_actions,
            boss_team_actions,
        )
    finally:
        for uma, multiplier, _, _, _ in boosts:
            for stat in ("speed", "power", "guts"):
                uma.race_stats[stat] /= multiplier
    _add_world_boss_narration(state, boss)
    presentations.extend(state.skill_presentations)
    for uma, _, stamina_multiplier, before_stamina, skill_id in boosts:
        normal_spent = max(0.0, before_stamina - uma.stamina_remaining)
        extra_spent = normal_spent * max(0.0, stamina_multiplier - 1.0)
        uma.stamina_remaining = max(0.0, uma.stamina_remaining - extra_spent)
        definition = get_unique_skill(skill_id)
        if not definition.metadata.get("run_replacement"):
            add_public_event(
                state,
                f"{uma.display_name} unleashed {definition.name}!",
            )
    for display_name, skill_name in failed_skills:
        add_public_event(
            state,
            f"{display_name}'s {skill_name} faltered and produced only "
            "20% of its expected movement.",
        )
    return {
        "state": state,
        "skill_presentations": [
            presentation for presentation in presentations if presentation
        ],
    }


def raid_won(state):
    return state.completed and state.winner_team == 1


def grant_raid_rewards(participants, boss, *, session_id=None):
    rewards = []
    participants = list(participants)
    party_ids = {int(p["user_id"]) for p in participants}
    if len(party_ids) != len(participants):
        raise ValueError("A Raid participant appears more than once.")
    with database_connection() as connection:
        reward_date = raid_date_key()
        if session_id is not None:
            reservations = claim_attempt_session(
                connection, mode="raid", session_id=session_id,
            )
            if {int(row["user_id"]) for row in reservations} != party_ids:
                raise ValueError("Raid attempt reservation missing or party changed.")
            dates = {str(row["attempt_date"]) for row in reservations}
            if len(dates) != 1:
                raise ValueError("Raid attempt reservation dates disagree.")
            reward_date = dates.pop()
        for user_id in sorted(party_ids):
            if lock_carat_balance(connection, user_id) is None:
                raise ValueError("A Raid participant no longer has a game account.")
        for participant in participants:
            user_id = int(participant["user_id"])
            first_clear = (
                connection.execute(
                    """
                    SELECT 1
                    FROM raid_first_clears
                    WHERE user_id = ? AND boss_id = ?
                    """,
                    (user_id, boss["boss_id"]),
                ).fetchone()
                is None
            )
            clear_amount = raid_clear_carats(boss)
            first_bonus = raid_first_clear_bonus(boss)
            amount = clear_amount + (first_bonus if first_clear else 0)
            now = utc_now_string()
            balance_before, balance_after = apply_carat_delta(
                connection, user_id, amount, now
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
                    amount,
                    balance_before,
                    balance_after,
                    f"{raid_mode_label(boss)} clear — {boss['display_name']}",
                    "monthly_world_boss" if is_world_boss(boss) else "weekly_raid",
                    f"{boss['boss_id']}:{reward_date}",
                    now,
                ),
            )
            if first_clear:
                connection.execute(
                    """
                    INSERT INTO raid_first_clears (
                        user_id,
                        boss_id,
                        cleared_at
                    )
                    VALUES (?, ?, ?)
                    """,
                    (user_id, boss["boss_id"], now),
                )
                item_key = boss["rewards"]["held_item_key"]
                connection.execute(
                    """
                    INSERT INTO items (
                        user_id,
                        item_key,
                        quantity,
                        updated_at
                    )
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT (user_id, item_key)
                    DO UPDATE SET
                        quantity = items.quantity + 1,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, item_key, now),
                )
                title = boss["clear_title"]
                connection.execute(
                    """
                    INSERT OR IGNORE INTO player_titles (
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
                        user_id,
                        title["key"],
                        title["display_name"],
                        title["image_filename"],
                        title.get(
                            "unlock_requirement",
                            f"Clear the {raid_mode_label(boss)} "
                            f"against {boss['display_name']}.",
                        ),
                        now,
                    ),
                )
            rewards.append(
                {
                    "user_id": user_id,
                    "first_clear": first_clear,
                    "carats": amount,
                }
            )
    return rewards
