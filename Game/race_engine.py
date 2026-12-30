import copy
import math
import random
from dataclasses import dataclass, field
from typing import Optional

from .game_config import (
    RACE_DISTANCE_WEIGHTS,
    DIRT_STAMINA_EQUIVALENT_DISTANCE_BONUS,
    DISTANCE_APTITUDE_MODIFIERS,
    DISTANCE_CATEGORIES,
    DISTANCE_TRAVEL_DIVISOR,
    DUEL_POWER_DISTANCE_DIVISOR,
    DUEL_RANGE_METERS,
    DUEL_STAMINA_COST,
    DUEL_START_RACE_FRACTION,
    EXHAUSTED_CAN_PUSH,
    EXHAUSTED_SPEED_MULTIPLIER,
    FAILED_MOVEMENT_FRACTION,
    FAILED_RECOVER_STAMINA_FRACTION,
    GUTS_DEFENSE_STAMINA_COST,
    LATE_START_NUMERATOR,
    LATE_START_SPEED_MULTIPLIER,
    MAX_LATE_START_CHANCE,
    MAX_PUSH_ACTIONS_PER_TEAM_PER_TURN,
    POWER_VS_GUTS_ATTACKER_EXTRA_STAMINA,
    POWER_VS_GUTS_ATTACKER_OVERWHELMING_STUN_TURNS,
    POWER_VS_GUTS_ATTACKER_RUSHED_CHANCES,
    POWER_VS_GUTS_DEFENDER_EXTRA_STAMINA,
    POWER_VS_GUTS_DEFENDER_MOVEMENT_MULTIPLIERS,
    POWER_VS_GUTS_DEFENDER_RUSHED_CHANCES,
    POWER_VS_POWER_LOSER_EXTRA_STAMINA,
    POWER_VS_POWER_LOSER_RUSHED_CHANCES,
    POWER_VS_POWER_OVERWHELMING_STUN_TURNS,
    PUSH_ATTEMPT_STAMINA_COST,
    PUSH_CLEAR_MARGIN_RATIO,
    PUSH_DISTANCE_CONNECTION_CHANCES,
    PUSH_DOMINANT_MARGIN_RATIO,
    PUSH_MARGIN_INTENSITY_ALPHA,
    PUSH_MARGIN_INTENSITY_BETA,
    PUSH_MARGIN_INTENSITY_SCALE,
    PUSH_MARGIN_STAT_INFLUENCE_EXPONENT,
    PUSH_MOVEMENT_POWER_DIVISOR,
    PUSH_OVERWHELMING_MARGIN_RATIO,
    PUSH_RANGE_METERS,
    RACE_BONUS_SPEED_PERCENT_PER_THRESHOLD,
    RACE_BONUS_STAT_COUNT_WEIGHTS,
    RACE_BONUS_STAT_THRESHOLD,
    RACE_STAT_POST_CAP_EFFECTIVENESS,
    RACE_STAT_SOFT_CAP,
    RECOVER_STAMINA_FRACTION,
    RUSHED_BASE_CHANCE,
    RUSHED_COLLISION_CHANCE_BONUS,
    RUSHED_MAX_GUTS_PROTECTION,
    RUSHED_MAXIMUM_CHANCE,
    RUSHED_MAXIMUM_TURNS,
    RUSHED_MINIMUM_TURNS,
    RUSHED_SPEED_MULTIPLIER,
    RUSHED_STAMINA_MULTIPLIER,
    SPEED_ROLL_MAXIMUM_MULTIPLIER,
    SPEED_ROLL_MINIMUM_MULTIPLIER,
    STAT_NAMES,
    SURFACE_APTITUDE_MODIFIERS,
    TRAVEL_STAMINA_BASE_COST_PER_METER,
    TRAVEL_STAMINA_DISTANCE_SCALING,
    UNDEFENDED_POWER_VS_GUTS_SEVERITY,
    UNOPPOSED_POWER_VS_POWER_SEVERITY,
    WIT_FAILURE_NUMERATOR,
    TRAVEL_STAMINA_DISTANCE_SCALING_START_METERS,
)
from .held_items import HELD_ITEM_DEFINITIONS, get_held_items
from .racetracks import random_racetrack
from .stats import calculate_uma_stats, roll_mood
from .support_decks import deck_is_complete
from .teams import team_is_complete
from .unique_skills import (
    build_unique_skill_presentation,
    get_uma_unique_skills,
    get_unique_skill,
    set_held_unique_skill_ids,
)

# =========================================================
# DATA CLASSES
# =========================================================


@dataclass
class RaceConditions:
    surface: str
    distance_category: str
    distance_meters: int
    bonus_stats: list[str]
    race_name: str = ""
    venue: str = ""


@dataclass
class RaceAction:
    action_type: str
    target_team: Optional[int] = None
    target_slot: Optional[int] = None


@dataclass
class RaceUma:
    owner_id: int
    team_number: int
    team_slot: int
    trainee_card_id: int
    display_name: str
    current_stars: int
    build_stats: dict[str, float]
    aptitudes: dict[str, str]
    mood: str
    mood_modifier: float
    race_stats: dict[str, float]
    support_snapshot: list[dict]
    position: float = 0.0
    stamina_maximum: float = 0.0
    stamina_remaining: float = 0.0
    stunned_turns: int = 0
    rushed_turns: int = 0
    late_start: bool = False
    finished: bool = False
    finish_turn: Optional[int] = None
    finish_position: Optional[float] = None
    finish_fraction: Optional[float] = None
    finish_tiebreaker: Optional[float] = None
    collision_rush_bonus: float = 0.0
    last_action: Optional[str] = None
    last_action_succeeded: Optional[bool] = None
    exhausted_announced: bool = False


@dataclass
class RaceState:
    conditions: RaceConditions
    teams: dict[int, list[RaceUma]]
    turn_number: int = 1
    completed: bool = False
    winner_team: Optional[int] = None
    winner_owner_id: Optional[int] = None
    winning_uma_slot: Optional[int] = None
    winning_uma_name: Optional[str] = None
    event_log: list[dict] = field(default_factory=list)
    private_event_logs: dict[int, list[dict]] = field(default_factory=dict)
    skill_presentations: list[dict] = field(default_factory=list)
    position_history: dict[int, dict[str, dict[str, float]]] = field(
        default_factory=dict
    )


# =========================================================
# BASIC RANDOM HELPERS
# =========================================================


def weighted_choice(weights):
    choices = list(weights.keys())
    values = [weights[choice] for choice in choices]
    return random.choices(choices, weights=values, k=1)[0]


def clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def classify_race_event(message, private=False):
    if private:
        return "details"
    text = str(message).lower()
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


def add_public_event(state, message, category=None):
    state.event_log.append(
        {
            "category": (category or classify_race_event(message)),
            "message": str(message),
        }
    )


def add_private_event(state, owner_id, message):
    owner_id = int(owner_id)
    if owner_id not in state.private_event_logs:
        state.private_event_logs[owner_id] = []
    state.private_event_logs[owner_id].append(
        {"category": "details", "message": str(message)}
    )


def get_stamina_percentage(uma, amount):
    maximum = max(1.0, float(uma.stamina_maximum))
    return float(amount) / maximum * 100.0


# =========================================================
# RACE-CONDITION GENERATION
# =========================================================


def generate_race_conditions():
    surface_weights = {
        surface: sum(distance_weights.values())
        for surface, distance_weights in RACE_DISTANCE_WEIGHTS.items()
    }
    surface = weighted_choice(surface_weights)
    distance_meters = weighted_choice(RACE_DISTANCE_WEIGHTS[surface])
    distance_category = get_distance_category(distance_meters)

    bonus_stat_count = weighted_choice(RACE_BONUS_STAT_COUNT_WEIGHTS)
    bonus_stats = random.sample(list(STAT_NAMES), k=bonus_stat_count)

    return RaceConditions(
        surface=surface,
        distance_category=distance_category,
        distance_meters=distance_meters,
        bonus_stats=bonus_stats,
        venue=random_racetrack(surface),
    )


def get_distance_category(distance_meters):
    distance_meters = int(distance_meters)
    for category_name, category_data in DISTANCE_CATEGORIES.items():
        if category_data["minimum"] <= distance_meters <= category_data["maximum"]:
            return category_name
    raise ValueError("That race distance is invalid.")


# =========================================================
# WIT
# =========================================================


def get_wit_failure_chance(wit):
    wit = max(1.0, float(wit))
    return clamp(WIT_FAILURE_NUMERATOR / wit, 0.0, 1.0)


def get_wit_success_chance(wit):
    return 1.0 - get_wit_failure_chance(wit)


def _all_racers(state):
    return [racer for team in state.teams.values() for racer in team]


def _racer_key(uma):
    return (int(uma.team_number), int(uma.team_slot))


def _obey_definition(uma):
    for definition in get_uma_unique_skills(uma):
        if definition and definition.metadata.get("obey_passive"):
            return definition
    return None


def _obey_active(uma):
    return int(getattr(uma, "_obey_active_turns", 0)) > 0


def _active_obey_tier(uma):
    if not _obey_active(uma):
        return 0
    return int(getattr(uma, "_obey_active_tier", 0))


def _obey_wit_modifier(state, uma):
    """Return additive relative modifiers to an Uma's Wit failure chance."""
    modifier = 0.0
    holder_tier = _active_obey_tier(uma)
    if holder_tier:
        holder_definition = _obey_definition(uma)
        protection = holder_definition.metadata.get("wit_failure_reduction", {})
        modifier -= float(protection.get(holder_tier, 0.0))

    target_key = _racer_key(uma)
    for source in _all_racers(state):
        source_tier = _active_obey_tier(source)
        if not source_tier or source.team_number == uma.team_number:
            continue
        targets = set(getattr(source, "_obey_debuff_targets", set()))
        if target_key not in targets:
            continue
        definition = _obey_definition(source)
        increases = definition.metadata.get("enemy_wit_failure_increase", {})
        modifier += float(increases.get(source_tier, 0.0))
    return modifier


def roll_action_success(wit, state=None, uma=None):
    base_failure_chance = get_wit_failure_chance(wit)
    modifier = (
        _obey_wit_modifier(state, uma)
        if state is not None and uma is not None
        else 0.0
    )
    failure_chance = clamp(
        base_failure_chance * max(0.0, 1.0 + modifier),
        0.0,
        1.0,
    )
    roll = random.random()
    base_succeeded = roll >= base_failure_chance
    succeeded = roll >= failure_chance
    changed_by_unique = None
    if base_succeeded and not succeeded:
        changed_by_unique = "caused_failure"
    elif not base_succeeded and succeeded:
        changed_by_unique = "prevented_failure"
    if (
        not succeeded
        and uma is not None
        and getattr(uma, "_perfect_active", False)
        and getattr(uma, "_boss_unique_skill_id", None) == "a_perfect_victory"
        and not getattr(uma, "_perfect_saved_failure", False)
    ):
        succeeded = True
        failure_chance = 0.0
        changed_by_unique = "prevented_failure"
        uma._perfect_saved_failure = True
    return {
        "succeeded": succeeded,
        "roll": roll,
        "failure_chance": failure_chance,
        "success_chance": 1.0 - failure_chance,
        "base_failure_chance": base_failure_chance,
        "wit_failure_modifier": modifier,
        "changed_by_unique": changed_by_unique,
    }


def get_late_start_chance(wit):
    wit = max(1.0, float(wit))
    return min(MAX_LATE_START_CHANCE, LATE_START_NUMERATOR / wit)


def roll_late_start(wit):
    chance = get_late_start_chance(wit)
    roll = random.random()
    return {"late_start": roll < chance, "roll": roll, "chance": chance}


# =========================================================
# RUSHED
# =========================================================


def get_rushed_chance(guts, collision_bonus=0.0):
    guts = clamp(float(guts), 0.0, 1200.0)
    protection = guts / 1200.0 * RUSHED_MAX_GUTS_PROTECTION
    chance = RUSHED_BASE_CHANCE - protection + float(collision_bonus)
    return clamp(chance, 0.0, RUSHED_MAXIMUM_CHANCE)


def attempt_rushed_status(uma):
    if uma.rushed_turns > 0:
        return False
    chance = get_rushed_chance(
        guts=uma.race_stats["guts"], collision_bonus=(uma.collision_rush_bonus)
    )
    uma.collision_rush_bonus = 0.0
    if random.random() >= chance:
        return False
    uma.rushed_turns = random.randint(RUSHED_MINIMUM_TURNS, RUSHED_MAXIMUM_TURNS)
    return True


# =========================================================
# PRE-RACE STAT CALCULATION
# =========================================================


def get_aptitude_modifier(aptitudes, key, modifier_table):
    grade = aptitudes.get(key, "G").upper()
    return modifier_table.get(grade, -0.90)


def calculate_bonus_stat_speed_modifier(build_stats, bonus_stats):
    total_modifier = 0.0
    for stat_name in bonus_stats:
        stat_value = float(build_stats.get(stat_name, 0.0))
        thresholds_reached = math.floor(stat_value / RACE_BONUS_STAT_THRESHOLD)
        total_modifier += thresholds_reached * RACE_BONUS_SPEED_PERCENT_PER_THRESHOLD
    return total_modifier


def apply_race_stat_soft_cap(value):
    """Return the effective base stat used by the race engine.

    The first 1,200 points retain full value. Any amount above 1,200
    contributes at half effectiveness. Percentage modifiers such as mood
    and aptitudes are applied after this conversion.
    """
    value = max(0.0, float(value))
    if value <= RACE_STAT_SOFT_CAP:
        return value
    return (
        RACE_STAT_SOFT_CAP
        + (value - RACE_STAT_SOFT_CAP) * RACE_STAT_POST_CAP_EFFECTIVENESS
    )


def calculate_pre_race_stats(build_stats, aptitudes, mood_modifier, conditions):
    # Phase order:
    #
    # 1–4 already occurred while building build_stats.
    # 5. Mood applies to all five stats.
    # 6. Surface aptitude applies to Power and Guts.
    # 7. Distance aptitude applies to Speed.
    # 8. Selected bonus stats add a Speed modifier.
    # 9. Temporary effects happen per turn.
    race_stats = {
        stat_name: apply_race_stat_soft_cap(build_stats[stat_name])
        * (1.0 + mood_modifier)
        for stat_name in STAT_NAMES
    }
    surface_modifier = get_aptitude_modifier(
        aptitudes=aptitudes,
        key=conditions.surface,
        modifier_table=(SURFACE_APTITUDE_MODIFIERS),
    )
    race_stats["power"] *= 1.0 + surface_modifier
    race_stats["guts"] *= 1.0 + surface_modifier
    distance_modifier = get_aptitude_modifier(
        aptitudes=aptitudes,
        key=conditions.distance_category,
        modifier_table=(DISTANCE_APTITUDE_MODIFIERS),
    )
    race_stats["speed"] *= 1.0 + distance_modifier
    # This deliberately uses the pre-race build values,
    # before mood and aptitude.
    bonus_speed_modifier = calculate_bonus_stat_speed_modifier(
        build_stats=build_stats, bonus_stats=(conditions.bonus_stats)
    )
    race_stats["speed"] *= 1.0 + bonus_speed_modifier
    return {
        "race_stats": race_stats,
        "surface_modifier": surface_modifier,
        "distance_modifier": distance_modifier,
        "bonus_speed_modifier": bonus_speed_modifier,
    }


# =========================================================
# TEAM SNAPSHOTS
# =========================================================


def validate_race_ready(user_id):
    if not team_is_complete(user_id):
        raise ValueError("The trainer must have three equipped trainees.")
    for team_slot in range(1, 4):
        if not deck_is_complete(user_id, team_slot):
            raise ValueError(
                f"Team slot {team_slot} does not have a complete six-card deck."
            )
    return True


def snapshot_team(user_id, team_number, conditions):
    validate_race_ready(user_id)
    snapshot = []
    for team_slot in range(1, 4):
        calculated = calculate_uma_stats(user_id, team_slot)
        if calculated is None:
            raise ValueError(f"Team slot {team_slot} is empty.")
        mood_result = roll_mood(calculated["mood_distribution"])
        race_calculation = calculate_pre_race_stats(
            build_stats=(calculated["exact_stats"]),
            aptitudes=(calculated["aptitudes"]),
            mood_modifier=(mood_result["stat_modifier"]),
            conditions=conditions,
        )
        race_stats = race_calculation["race_stats"]
        late_start_result = roll_late_start(race_stats["wit"])
        uma = RaceUma(
            owner_id=int(user_id),
            team_number=int(team_number),
            team_slot=team_slot,
            trainee_card_id=int(calculated["trainee_card_id"]),
            display_name=(calculated["display_name"]),
            current_stars=int(calculated["current_stars"]),
            build_stats=copy.deepcopy(calculated["exact_stats"]),
            aptitudes=copy.deepcopy(calculated["aptitudes"]),
            mood=(mood_result["mood"]),
            mood_modifier=float(mood_result["stat_modifier"]),
            race_stats=copy.deepcopy(race_stats),
            support_snapshot=copy.deepcopy(calculated["supports"]),
            stamina_maximum=float(race_stats["stamina"]),
            stamina_remaining=float(race_stats["stamina"]),
            late_start=bool(late_start_result["late_start"]),
        )
        held_items = get_held_items(user_id, calculated["trainee_card_id"])
        set_held_unique_skill_ids(
            uma,
            [
                definition.get("skill_id")
                for held in held_items
                if (definition := HELD_ITEM_DEFINITIONS.get(held["item_key"], {})).get(
                    "type"
                )
                == "raid_unique"
            ],
        )
        snapshot.append(uma)
    return snapshot


def create_race_state(player_one_id, player_two_id, conditions=None):
    if int(player_one_id) == int(player_two_id):
        raise ValueError("A trainer cannot race themselves.")
    if conditions is None:
        conditions = generate_race_conditions()
    team_one = snapshot_team(
        user_id=player_one_id, team_number=1, conditions=conditions
    )
    team_two = snapshot_team(
        user_id=player_two_id, team_number=2, conditions=conditions
    )
    state = RaceState(conditions=conditions, teams={1: team_one, 2: team_two})
    for team_number, team in state.teams.items():
        for uma in team:
            if uma.late_start:
                add_public_event(
                    state,
                    f"{uma.display_name} from Team {team_number} had a Late Start.",
                )
    return state


# =========================================================
# RACE HELPERS
# =========================================================


def get_uma(state, team_number, team_slot):
    team_number = int(team_number)
    team_slot = int(team_slot)
    for uma in state.teams.get(team_number, []):
        if uma.team_slot == team_slot:
            return uma
    raise ValueError("Race trainee could not be found.")


def _team_slots(state, team_number):
    return [uma.team_slot for uma in state.teams.get(int(team_number), [])]


def get_distance_between(first, second):
    return abs(first.position - second.position)


def is_push_target_eligible(attacker, defender, turn_number):
    if turn_number == 1:
        return False
    if attacker.finished or defender.finished:
        return False
    if attacker.stunned_turns > 0:
        return False
    if attacker.stamina_remaining <= 0 and not EXHAUSTED_CAN_PUSH:
        return False
    return get_distance_between(attacker, defender) <= PUSH_RANGE_METERS


# =========================================================
# ACTION VALIDATION
# =========================================================


def normalize_action(action):
    if isinstance(action, RaceAction):
        return action
    if not isinstance(action, dict):
        raise ValueError("Each race action must be a dictionary.")
    return RaceAction(
        action_type=str(action.get("action_type", "")).strip().lower(),
        target_team=(
            int(action["target_team"])
            if action.get("target_team") is not None
            else None
        ),
        target_slot=(
            int(action["target_slot"])
            if action.get("target_slot") is not None
            else None
        ),
    )


def validate_team_actions(state, team_number, actions):
    team_number = int(team_number)
    expected_slots = set(_team_slots(state, team_number))
    if set(actions.keys()) != expected_slots:
        raise ValueError("Actions must be submitted for every team slot.")
    normalized = {}
    push_count = 0
    for team_slot, raw_action in actions.items():
        uma = get_uma(state, team_number, team_slot)
        action = normalize_action(raw_action)
        if uma.finished:
            normalized[team_slot] = RaceAction(action_type="finished")
            continue
        if action.action_type not in {"run", "push", "recover"}:
            raise ValueError("Action must be Run, Push, or Recover.")
        if uma.stunned_turns > 0 and action.action_type != "recover":
            normalized[team_slot] = RaceAction(action_type="stunned")
            continue
        if action.action_type == "push":
            if state.turn_number == 1:
                raise ValueError("Push cannot be used on the first turn.")
            push_count += 1
            if action.target_team is None or action.target_slot is None:
                raise ValueError("Push requires a target.")
            if action.target_team == team_number:
                raise ValueError("A trainee cannot push their own teammate.")
            target = get_uma(state, action.target_team, action.target_slot)
            if not is_push_target_eligible(
                attacker=uma, defender=target, turn_number=(state.turn_number)
            ):
                raise ValueError(
                    f"{target.display_name} is not an eligible Push target."
                )
        normalized[team_slot] = action
    if push_count > MAX_PUSH_ACTIONS_PER_TEAM_PER_TURN:
        raise ValueError("Only one trainee per team may choose Push each turn.")
    return normalized


# =========================================================
# MOVEMENT AND STAMINA
# =========================================================


def spend_stamina(uma, amount):
    amount = max(0.0, float(amount))
    nowhere_effects = getattr(uma, "_rest_nowhere_boss_sources", {})
    if nowhere_effects:
        amount *= max(effect[1] for effect in nowhere_effects.values())
    spent = min(uma.stamina_remaining, amount)
    uma.stamina_remaining = max(0.0, uma.stamina_remaining - amount)
    return spent


def check_exhaustion_transition(state, uma):
    if uma.stamina_remaining <= 0 and not uma.exhausted_announced:
        uma.exhausted_announced = True
        add_public_event(state, f"{uma.display_name} became Exhausted.")
        add_private_event(
            state,
            uma.owner_id,
            f"{uma.display_name} reached 0 Stamina and became Exhausted.",
        )
    elif uma.stamina_remaining > 0 and uma.exhausted_announced:
        uma.exhausted_announced = False
        add_public_event(state, f"{uma.display_name} recovered from Exhaustion.")
        add_private_event(
            state, uma.owner_id, f"{uma.display_name} is no longer Exhausted."
        )


def spend_stamina_with_log(state, uma, amount, reason):
    stamina_before = float(uma.stamina_remaining)
    spent = spend_stamina(uma, amount)
    if spent > 0:
        add_private_event(
            state,
            uma.owner_id,
            f"{uma.display_name} spent "
            f"{spent:.1f} Stamina from {reason} "
            f"({stamina_before:.1f} → "
            f"{uma.stamina_remaining:.1f}).",
        )
    check_exhaustion_transition(state, uma)
    return spent


def add_wit_unique_event(state, uma, action_check):
    changed = action_check.get("changed_by_unique")
    if changed == "caused_failure":
        add_public_event(
            state,
            f"{uma.display_name} was thrown off by an opponent's "
            "All In on Japan's Stage.",
            category="status",
        )
    elif changed == "prevented_failure":
        add_public_event(
            state,
            f"{uma.display_name}'s All In on Japan's Stage kept them composed.",
            category="status",
        )


def _is_marked_nowhere(state, uma):
    racer_key = _racer_key(uma)

    for marker in _all_racers(state):
        if marker.team_number == uma.team_number:
            continue

        marks = getattr(marker, "_rest_nowhere_marks", set())
        if racer_key in marks:
            return True

    return False


def _public_action_name(state, uma):
    if _is_marked_nowhere(state, uma):
        return f"🔚 **[Nowhere]** {uma.display_name}"

    return uma.display_name


def perform_recover(state, uma):
    public_name = _public_action_name(state, uma)
    action_check = roll_action_success(
        uma.race_stats["wit"],
        state=state,
        uma=uma,
    )
    add_wit_unique_event(state, uma, action_check)
    uma.last_action = "recover"
    uma.last_action_succeeded = action_check["succeeded"]
    stamina_before = float(uma.stamina_remaining)
    recovery_fraction = (
        RECOVER_STAMINA_FRACTION
        if action_check["succeeded"]
        else FAILED_RECOVER_STAMINA_FRACTION
    )
    recovery_amount = uma.stamina_maximum * recovery_fraction
    uma.stamina_remaining = min(
        uma.stamina_maximum, uma.stamina_remaining + recovery_amount
    )
    actual_recovered = uma.stamina_remaining - stamina_before
    percentage_recovered = get_stamina_percentage(uma, actual_recovered)
    if actual_recovered <= 0:
        add_public_event(
            state,
            f"{public_name} used Recover but was already at maximum Stamina.",
        )
        add_private_event(
            state, uma.owner_id, f"{uma.display_name} used Recover at full Stamina."
        )
    elif action_check["succeeded"]:
        add_public_event(
            state,
            f"{public_name} recovered about "
            f"{percentage_recovered:.0f}% of their "
            "maximum Stamina.",
        )
        add_private_event(
            state,
            uma.owner_id,
            f"{uma.display_name} recovered "
            f"{actual_recovered:.1f} Stamina "
            f"({stamina_before:.1f} → "
            f"{uma.stamina_remaining:.1f}).",
        )
    else:
        add_public_event(
            state,
            f"{public_name}'s Recover faltered, but still restored about "
            f"{percentage_recovered:.0f}% of their maximum Stamina.",
        )
        add_private_event(
            state,
            uma.owner_id,
            f"{uma.display_name} failed their Recover Wit check but recovered "
            f"{actual_recovered:.1f} Stamina "
            f"({stamina_before:.1f} → {uma.stamina_remaining:.1f}).",
        )
    check_exhaustion_transition(state, uma)
    return {
        "succeeded": action_check["succeeded"],
        "recovered": actual_recovered,
        "stamina_before": stamina_before,
        "stamina_after": uma.stamina_remaining,
        "stamina_maximum": uma.stamina_maximum,
        "wit_check": action_check,
    }


def get_temporary_speed(uma, state):
    speed = float(uma.race_stats["speed"])
    nowhere_effects = getattr(uma, "_rest_nowhere_boss_sources", {})
    if nowhere_effects:
        speed *= min(effect[0] for effect in nowhere_effects.values())
    obey_tier = _active_obey_tier(uma)
    if obey_tier:
        definition = _obey_definition(uma)
        wit_percentages = definition.metadata.get("wit_speed_percent", {})
        percentage = float(wit_percentages.get(obey_tier, 0.0))
        raw_speed = float(uma.build_stats.get("speed", 0.0))
        raw_wit = float(uma.build_stats.get("wit", 0.0))
        old_effective = apply_race_stat_soft_cap(raw_speed)
        new_effective = apply_race_stat_soft_cap(
            raw_speed + raw_wit * percentage
        )
        if old_effective > 0:
            speed *= new_effective / old_effective
    guts_speed_bonus = float(uma.race_stats["guts"]) / 6.0
    speed += guts_speed_bonus
    if uma.stamina_remaining <= 0:
        speed *= EXHAUSTED_SPEED_MULTIPLIER
    if state.turn_number == 1 and uma.late_start:
        speed *= LATE_START_SPEED_MULTIPLIER
    if uma.rushed_turns > 0:
        speed *= RUSHED_SPEED_MULTIPLIER
    return speed


def _unique_definition(uma, metadata_key):
    for definition in get_uma_unique_skills(uma):
        if definition and definition.metadata.get(metadata_key):
            return definition
    return None


def _progressive_power_distance(
    *,
    position,
    race_distance,
    base_rate,
    power_rate,
    step,
):
    """Integrate a Run action across every crossed 1% race boundary."""
    remaining_time = 1.0
    travelled = 0.0
    current_position = max(0.0, float(position))
    race_distance = max(1.0, float(race_distance))
    while remaining_time > 1e-9:
        progress_index = min(99, int(current_position / race_distance * 100.0))
        coefficient = min(1.0, (progress_index + 1) * float(step))
        rate = max(0.0, float(base_rate) + float(power_rate) * coefficient)
        if rate <= 0:
            break
        next_boundary = race_distance * (progress_index + 1) / 100.0
        if next_boundary <= current_position + 1e-9:
            next_boundary = race_distance * (progress_index + 2) / 100.0
        distance_to_boundary = max(0.0, next_boundary - current_position)
        time_to_boundary = distance_to_boundary / rate
        if time_to_boundary >= remaining_time or next_boundary >= race_distance:
            segment = rate * remaining_time
            travelled += segment
            current_position += segment
            break
        travelled += distance_to_boundary
        current_position = next_boundary
        remaining_time -= time_to_boundary
    return travelled


def _crossed_progress_zones(position_before, position_after, race_distance):
    """Return every whole 1% boundary crossed by an action."""
    race_distance = max(1.0, float(race_distance))
    start = clamp(float(position_before), 0.0, race_distance)
    end = clamp(float(position_after), 0.0, race_distance)
    if end <= start:
        return []
    first_zone = int(start / race_distance * 100.0) + 1
    last_zone = min(100, int((end / race_distance * 100.0) + 1e-9))
    return list(range(first_zone, last_zone + 1))


def _add_progressive_power_events(
    state,
    uma,
    definition,
    position_before,
    position_after,
    race_distance,
):
    zones = _crossed_progress_zones(
        position_before,
        position_after,
        race_distance,
    )
    if not zones:
        return
    step = float(
        definition.metadata.get("progressive_power_per_percent", 0.0)
    )
    color = int(definition.metadata.get("presentation_color", 3447003))
    for zone in zones:
        contribution = min(1.0, min(100, zone + 1) * step)
        state.skill_presentations.append(
            {
                "title": f"🔵 Tremendous Machine • {zone}% Zone",
                "description": (
                    f"**{uma.display_name}** crossed the **{zone}%** distance "
                    f"zone.\nPower contribution rose to "
                    f"**{contribution * 100:g}%**."
                ),
                "skill_name": definition.name,
                "color": color,
                "rapid": True,
                "delay": 0.15,
            }
        )
    final_zone = zones[-1]
    final_contribution = min(1.0, min(100, final_zone + 1) * step)
    add_public_event(
        state,
        f"{uma.display_name}'s Tremendous Machine crossed "
        f"{len(zones)} one-percent distance zone"
        f"{'s' if len(zones) != 1 else ''}; Power contribution reached "
        f"{final_contribution * 100:g}%.",
        category="status",
    )


def _rest_nowhere_bonus(uma):
    definition = _unique_definition(uma, "rest_nowhere")
    if definition is None or not getattr(uma, "_rest_nowhere_active", False):
        return 0.0
    mark_count = len(getattr(uma, "_rest_nowhere_marks", set()))
    return min(
        float(definition.metadata.get("maximum_bonus", 0.0)),
        mark_count * float(definition.metadata.get("bonus_per_mark", 0.0)),
    )


def _perfect_run_effects(uma):
    definition = _unique_definition(uma, "a_perfect_victory")
    if definition is None or not getattr(uma, "_perfect_active", False):
        return 0.0, 0.0
    bonuses = tuple(definition.metadata.get("run_movement_bonuses", ()))
    age = max(0, int(getattr(uma, "_perfect_active_age", 0)))
    movement_bonus = bonuses[min(age, len(bonuses) - 1)] if bonuses else 0.0
    movement_bonus += float(getattr(uma, "_perfect_behind_bonus", 0.0))
    stamina_reduction = float(
        definition.metadata.get("run_stamina_reduction", 0.0)
    )
    return float(movement_bonus), stamina_reduction


def perform_selected_action(state, uma, action, movement_multiplier=1.0):
    if action.action_type == "run":
        forced_check = getattr(uma, "_forced_run_check", None)
        if hasattr(uma, "_forced_run_check"):
            delattr(uma, "_forced_run_check")
        return perform_run(
            state,
            uma,
            action_check=forced_check,
            movement_multiplier=movement_multiplier,
        )
    if action.action_type == "recover":
        return perform_recover(state, uma)
    return None


def get_travel_stamina_cost_per_meter(state):
    race_distance = float(state.conditions.distance_meters)
    effective_distance = race_distance
    if state.conditions.surface.strip().lower() == "dirt":
        effective_distance += DIRT_STAMINA_EQUIVALENT_DISTANCE_BONUS
    return (
        TRAVEL_STAMINA_BASE_COST_PER_METER
        + max(0.0, effective_distance - TRAVEL_STAMINA_DISTANCE_SCALING_START_METERS,)
        * TRAVEL_STAMINA_DISTANCE_SCALING
    )


def roll_run_check(uma, state=None):
    return roll_action_success(
        uma.race_stats["wit"],
        state=state,
        uma=uma,
    )


def perform_run(
    state, uma, action_check=None, duel_distance_adjustment=0.0, movement_multiplier=1.0
):
    public_name = _public_action_name(state, uma)
    if action_check is None:
        action_check = roll_run_check(uma, state)
    add_wit_unique_event(state, uma, action_check)
    uma.last_action = "run"
    uma.last_action_succeeded = action_check["succeeded"]
    temporary_speed = get_temporary_speed(uma, state)
    speed_roll = random.uniform(
        SPEED_ROLL_MINIMUM_MULTIPLIER, SPEED_ROLL_MAXIMUM_MULTIPLIER
    )
    turn_speed = temporary_speed * speed_roll
    race_distance = float(state.conditions.distance_meters)
    final_stretch_start = race_distance * 0.80
    position_before_run = float(uma.position)
    movement_scale = clamp(float(movement_multiplier), 0.0, 1.0)
    base_distance = (turn_speed / DISTANCE_TRAVEL_DIVISOR) * movement_scale
    effective_power = float(uma.race_stats["power"])
    progressive_definition = _unique_definition(uma, "run_replacement")
    early_power_used = False
    if progressive_definition is not None and getattr(
        uma, "_using_run_replacement", False
    ):
        step = float(
            progressive_definition.metadata.get(
                "progressive_power_per_percent",
                0.0,
            )
        )
        full_power_distance = (
            effective_power / DISTANCE_TRAVEL_DIVISOR * movement_scale
        )
        distance = _progressive_power_distance(
            position=position_before_run,
            race_distance=race_distance,
            base_rate=base_distance,
            power_rate=full_power_distance,
            step=step,
        )
        power_distance = max(0.0, distance - base_distance)
        late_race_fraction = (
            power_distance / full_power_distance if full_power_distance > 0 else 0.0
        )
    else:
        early_power_fraction = float(
            getattr(
                uma,
                "_rest_nowhere_early_power_fraction",
                0.0,
            )
        )
        if position_before_run >= final_stretch_start:
            natural_late_race_fraction = 1.0
        elif base_distance <= 0:
            natural_late_race_fraction = 0.0
        else:
            distance_until_final_stretch = max(
                0.0,
                final_stretch_start - position_before_run,
            )
            natural_late_race_fraction = clamp(
                (
                    base_distance
                    - distance_until_final_stretch
                )
                / base_distance,
                0.0,
                1.0,
            )
        late_race_fraction = max(
            early_power_fraction,
            natural_late_race_fraction,
        )
        early_power_used = (
            early_power_fraction
            > natural_late_race_fraction
        )
        power_distance = (
            effective_power
            / DISTANCE_TRAVEL_DIVISOR
            * late_race_fraction
            * movement_scale
        )
        distance = base_distance + power_distance
    if early_power_used:
        early_power_use_number = _consume_rest_nowhere_early_power(uma)
        early_power_definition = _unique_definition(uma, "rest_nowhere")
        early_power_limit = int(
            early_power_definition.metadata.get(
                "early_power_use_limit",
                0,
            )
        )
        use_text = (
            f" ({early_power_use_number}/{early_power_limit})"
            if early_power_limit > 0
            else ""
        )
        message = (
            f"{uma.display_name}'s The Rest Nowhere added "
            f"{early_power_fraction * 100:g}% of Power to Speed before "
            f"late race{use_text}."
        )
        add_public_event(state, message, category="status")
        add_private_event(state, uma.owner_id, message)
    nowhere_bonus = _rest_nowhere_bonus(uma)
    perfect_bonus, perfect_stamina_reduction = _perfect_run_effects(uma)
    unique_movement_bonus = nowhere_bonus + perfect_bonus
    distance_before_unique_movement = distance
    distance *= 1.0 + unique_movement_bonus
    if not action_check["succeeded"]:
        distance *= FAILED_MOVEMENT_FRACTION
    # Push disruption is already represented by movement_scale. Duel
    # adjustment is applied afterward so the two systems stay separate.
    distance = max(0.0, distance + float(duel_distance_adjustment))
    travel_cost_per_meter = get_travel_stamina_cost_per_meter(state)
    stamina_cost_before_unique = distance * travel_cost_per_meter
    stamina_cost = stamina_cost_before_unique
    stamina_cost *= 1.0 - nowhere_bonus
    nowhere_stamina_saved = stamina_cost_before_unique - stamina_cost
    before_perfect_reduction = stamina_cost
    stamina_cost *= 1.0 - perfect_stamina_reduction
    perfect_stamina_saved = before_perfect_reduction - stamina_cost
    obey_tier = _active_obey_tier(uma)
    if obey_tier:
        definition = _obey_definition(uma)
        reductions = definition.metadata.get("run_stamina_reduction", {})
        stamina_cost *= 1.0 - float(reductions.get(obey_tier, 0.0))
    if uma.rushed_turns > 0:
        stamina_cost *= RUSHED_STAMINA_MULTIPLIER
    stamina_before = float(uma.stamina_remaining)
    spent = spend_stamina(uma, stamina_cost)
    uma.position += distance
    if progressive_definition is not None and getattr(
        uma, "_using_run_replacement", False
    ):
        _add_progressive_power_events(
            state,
            uma,
            progressive_definition,
            position_before_run,
            uma.position,
            race_distance,
        )
    success_fraction = 1.0 if action_check["succeeded"] else FAILED_MOVEMENT_FRACTION
    unique_movement = (
        distance_before_unique_movement
        * unique_movement_bonus
        * success_fraction
    )
    if nowhere_bonus > 0:
        mark_count = len(getattr(uma, "_rest_nowhere_marks", set()))
        message = (
            f"The Rest Nowhere's {mark_count} active mark"
            f"{'s' if mark_count != 1 else ''} gave {uma.display_name} "
            f"+{nowhere_bonus * 100:g}% Run movement "
            f"(+{distance_before_unique_movement * nowhere_bonus * success_fraction:.1f}m) "
            f"and saved {nowhere_stamina_saved:.1f} Stamina."
        )
        add_public_event(state, message, category="status")
        add_private_event(state, uma.owner_id, message)
    if perfect_bonus > 0 or perfect_stamina_reduction > 0:
        message = (
            f"A Perfect Victory! added {unique_movement:.1f}m to "
            f"{uma.display_name}'s Run and saved "
            f"{perfect_stamina_saved:.1f} Stamina."
        )
        add_public_event(state, message, category="status")
        add_private_event(state, uma.owner_id, message)
    if action_check["succeeded"]:
        add_public_event(
            state,
            f"{public_name} ran {distance:.1f}m.",
        )
    else:
        add_public_event(
            state,
            f"{public_name}'s Run faltered, but they still moved "
            f"{distance:.1f}m.",
        )
    add_private_event(
        state,
        uma.owner_id,
        f"{uma.display_name} ran "
        f"{distance:.1f}m and spent "
        f"{spent:.1f} Stamina "
        f"({stamina_before:.1f} → "
        f"{uma.stamina_remaining:.1f}).",
    )
    check_exhaustion_transition(state, uma)
    if uma.position >= state.conditions.distance_meters and not uma.finished:
        remaining_before_finish = max(
            0.0, state.conditions.distance_meters - position_before_run
        )
        if distance > 0:
            finish_fraction = remaining_before_finish / distance
        else:
            finish_fraction = 1.0
        uma.finished = True
        uma.finish_turn = state.turn_number
        uma.finish_position = uma.position
        uma.finish_fraction = max(0.0, min(1.0, finish_fraction))
        uma.finish_tiebreaker = random.random()
        add_public_event(state, f"{uma.display_name} crossed the finish line!")
    return {
        "succeeded": action_check["succeeded"],
        "distance": distance,
        "turn_speed": turn_speed,
        "speed_roll": speed_roll,
        "stamina_cost": spent,
        "wit_check": action_check,
        "in_final_stretch": late_race_fraction > 0,
        "late_race_fraction": late_race_fraction,
        "power_contribution": effective_power * late_race_fraction,
        "duel_distance_adjustment": duel_distance_adjustment,
        "unique_movement_bonus": unique_movement_bonus,
    }


# =========================================================
# POWER AND GUTS CONTESTS
# =========================================================


def weighted_contest(first_value, second_value):
    first_value = max(0.0, float(first_value))
    second_value = max(0.0, float(second_value))
    total = first_value + second_value
    if total <= 0:
        first_chance = 0.50
    else:
        first_chance = first_value / total
    roll = random.random()
    return {
        "first_wins": roll < first_chance,
        "first_chance": first_chance,
        "second_chance": 1.0 - first_chance,
        "roll": roll,
    }


def _defender_obey_contest(attacker, defender):
    """Resolve Obey's defender-only Power-vs-Guts advantage."""
    tier = _active_obey_tier(defender)
    if tier >= 4:
        severity = "dominant" if tier >= 5 else None
        return {
            "first_wins": False,
            "first_chance": 0.0,
            "second_chance": 1.0,
            "roll": 1.0,
            "forced_by_obey": True,
            "minimum_defender_severity": severity,
        }

    first_value = max(0.0, float(attacker.race_stats["power"]))
    second_value = max(0.0, float(defender.race_stats["guts"]))
    total = first_value + second_value
    first_chance = 0.5 if total <= 0 else first_value / total
    defender_bonus = {1: 0.10, 2: 0.20, 3: 0.30}.get(tier, 0.0)
    first_chance = clamp(first_chance - defender_bonus, 0.05, 0.95)
    roll = random.random()
    return {
        "first_wins": roll < first_chance,
        "first_chance": first_chance,
        "second_chance": 1.0 - first_chance,
        "roll": roll,
        "forced_by_obey": False,
        "minimum_defender_severity": None,
    }


def _run_replacement_push_defense(defender, defender_action):
    if defender_action.action_type != "run":
        return None
    if not getattr(defender, "_using_run_replacement", False):
        return None
    definition = _unique_definition(defender, "run_replacement")
    if definition is None:
        return None
    severity = definition.metadata.get("automatic_push_defense")
    return str(severity) if severity else None


def apply_collision_rush_bonus(uma):
    uma.collision_rush_bonus = min(
        RUSHED_MAXIMUM_CHANCE, uma.collision_rush_bonus + RUSHED_COLLISION_CHANCE_BONUS
    )


def get_push_connection_chance(distance):
    distance = max(0.0, float(distance))
    for maximum_distance, chance in PUSH_DISTANCE_CONNECTION_CHANCES:
        if distance <= float(maximum_distance):
            return clamp(float(chance), 0.0, 1.0)
    return 0.0


def roll_push_attempt(attacker, defender, state=None):
    wit_check = roll_action_success(
        attacker.race_stats["wit"],
        state=state,
        uma=attacker,
    )
    if state is not None:
        add_wit_unique_event(state, attacker, wit_check)
    distance = abs(float(attacker.position) - float(defender.position))
    connection_chance = get_push_connection_chance(distance)
    connection_roll = random.random()
    connected = wit_check["succeeded"] and connection_roll < connection_chance
    return {
        "succeeded": connected,
        "wit_check": wit_check,
        "distance": distance,
        "connection_chance": connection_chance,
        "connection_roll": connection_roll,
        "failed_wit": not wit_check["succeeded"],
        "missed_connection": (
            wit_check["succeeded"] and connection_roll >= connection_chance
        ),
    }


def classify_push_margin(winner_value, loser_value):
    """Classify an already-resolved Push impact ratio."""
    winner_value = max(0.0, float(winner_value))
    loser_value = max(1.0, float(loser_value))
    ratio = winner_value / loser_value
    if ratio >= (PUSH_OVERWHELMING_MARGIN_RATIO):
        severity = "overwhelming"
    elif ratio >= (PUSH_DOMINANT_MARGIN_RATIO):
        severity = "dominant"
    elif ratio >= (PUSH_CLEAR_MARGIN_RATIO):
        severity = "clear"
    else:
        severity = "narrow"
    return {
        "severity": severity,
        "ratio": ratio,
    }


def roll_push_margin(winner_value, loser_value):
    """Return a continuous, stat-weighted Push impact result.

    The contest winner is resolved separately.  This roll determines how
    decisive that winner's Push is, so an underdog can very rarely land an
    overwhelming upset without making ordinary stat advantages irrelevant.
    """
    winner_value = max(0.0, float(winner_value))
    loser_value = max(1.0, float(loser_value))
    raw_stat_ratio = winner_value / loser_value
    stat_component = raw_stat_ratio ** PUSH_MARGIN_STAT_INFLUENCE_EXPONENT
    intensity_roll = random.betavariate(
        PUSH_MARGIN_INTENSITY_ALPHA,
        PUSH_MARGIN_INTENSITY_BETA,
    )
    impact_ratio = stat_component * (
        1.0 + PUSH_MARGIN_INTENSITY_SCALE * intensity_roll
    )
    result = classify_push_margin(impact_ratio, 1.0)
    result.update(
        {
            "raw_stat_ratio": raw_stat_ratio,
            "stat_component": stat_component,
            "intensity_roll": intensity_roll,
        }
    )
    return result


def apply_direct_rushed_chance(uma, chance):
    chance = clamp(float(chance), 0.0, 1.0)
    if chance <= 0 or uma.rushed_turns > 0:
        return False
    if random.random() >= chance:
        return False
    uma.rushed_turns = random.randint(RUSHED_MINIMUM_TURNS, RUSHED_MAXIMUM_TURNS)
    return True


def apply_push_movement(state, uma):
    if uma.finished:
        return 0.0
    distance = float(uma.race_stats["power"]) / PUSH_MOVEMENT_POWER_DIVISOR
    # Power already contains mood and aptitude effects. Rushed is a temporary
    # race modifier, so it applies afterward just like it does to Run speed.
    if uma.rushed_turns > 0:
        distance *= RUSHED_SPEED_MULTIPLIER
    distance = max(0.0, distance)
    position_before = float(uma.position)
    uma.position += distance
    add_public_event(
        state,
        f"{uma.display_name} gained {distance:.1f}m from winning the Push.",
        category="movement",
    )
    add_private_event(
        state,
        uma.owner_id,
        f"{uma.display_name}'s successful Push movement was {distance:.1f}m.",
    )
    if uma.position >= state.conditions.distance_meters and not uma.finished:
        remaining_before_finish = max(
            0.0, state.conditions.distance_meters - position_before
        )
        if distance > 0:
            finish_fraction = remaining_before_finish / distance
        else:
            finish_fraction = 1.0
        uma.finished = True
        uma.finish_turn = state.turn_number
        uma.finish_position = uma.position
        uma.finish_fraction = clamp(finish_fraction, 0.0, 1.0)
        uma.finish_tiebreaker = random.random()
        add_public_event(
            state,
            f"{uma.display_name} crossed the finish line!",
            category="movement",
        )
    return distance


def apply_push_penalty(
    state, uma, *, stamina_amount, rushed_chance, stamina_reason, stun_turns=0
):
    if stamina_amount > 0:
        spend_stamina_with_log(state, uma, stamina_amount, stamina_reason)
    became_rushed = apply_direct_rushed_chance(uma, rushed_chance)
    if became_rushed:
        add_public_event(state, f"{uma.display_name} became Rushed.", category="status")
        add_private_event(
            state,
            uma.owner_id,
            f"{uma.display_name} became Rushed for {uma.rushed_turns} turn(s).",
        )
    if stun_turns > 0:
        uma.stunned_turns = max(uma.stunned_turns, int(stun_turns))
        add_public_event(
            state,
            f"{uma.display_name} was stunned for their next turn.",
            category="status",
        )
        add_private_event(
            state,
            uma.owner_id,
            f"{uma.display_name} will be stunned for {int(stun_turns)} turn(s).",
        )
    check_exhaustion_transition(state, uma)


def apply_power_vs_power_result(state, winner, loser, severity):
    stamina_amount = POWER_VS_POWER_LOSER_EXTRA_STAMINA[severity]
    rushed_chance = POWER_VS_POWER_LOSER_RUSHED_CHANCES[severity]
    stun_turns = (
        POWER_VS_POWER_OVERWHELMING_STUN_TURNS if severity == "overwhelming" else 0
    )
    apply_push_penalty(
        state,
        loser,
        stamina_amount=stamina_amount,
        rushed_chance=rushed_chance,
        stamina_reason=(f"losing a {severity} Power clash"),
        stun_turns=stun_turns,
    )
    movement = apply_push_movement(state, winner)
    add_public_event(
        state,
        f"{winner.display_name} won a "
        f"{severity} Power clash against "
        f"{loser.display_name}.",
        category="interactions",
    )
    return {
        "winner": winner,
        "loser": loser,
        "severity": severity,
        "winner_movement": movement,
    }


def resolve_power_vs_power(state, first, second):
    add_public_event(
        state,
        f"{first.display_name} and "
        f"{second.display_name} collided "
        "while attempting to Push each other.",
        category="interactions",
    )
    # Both Push actions always pay their flat action cost.
    spend_stamina_with_log(state, first, PUSH_ATTEMPT_STAMINA_COST, "attempting a Push")
    spend_stamina_with_log(
        state, second, PUSH_ATTEMPT_STAMINA_COST, "attempting a Push"
    )
    contest = weighted_contest(first.race_stats["power"], second.race_stats["power"])
    if contest["first_wins"]:
        winner = first
        loser = second
    else:
        winner = second
        loser = first
    margin = roll_push_margin(winner.race_stats["power"], loser.race_stats["power"])
    result = apply_power_vs_power_result(state, winner, loser, margin["severity"])
    result["contest"] = contest
    result["margin_ratio"] = margin["ratio"]
    return result


def resolve_unopposed_power_vs_power(state, winner, loser, loser_attempt):
    spend_stamina_with_log(
        state,
        winner,
        PUSH_ATTEMPT_STAMINA_COST,
        "attempting a Push",
    )

    if not loser_attempt["failed_wit"]:
        spend_stamina_with_log(
            state,
            loser,
            PUSH_ATTEMPT_STAMINA_COST,
            "attempting a Push",
        )

    add_public_event(
        state,
        f"{loser.display_name} failed to complete "
        "their Push, leaving them open in the clash.",
        category="interactions",
    )
    result = apply_power_vs_power_result(
        state,
        winner,
        loser,
        UNOPPOSED_POWER_VS_POWER_SEVERITY,
    )
    result["unopposed"] = True
    return result


def resolve_power_vs_guts(state, attacker, defender, defender_action):
    add_public_event(
        state,
        f"{attacker.display_name} attempted to Push {defender.display_name}.",
        category="interactions",
    )
    attacker.last_action = "push"
    immediate_defense = _run_replacement_push_defense(
        defender,
        defender_action,
    )
    if immediate_defense == "overwhelming":
        spend_stamina_with_log(
            state,
            attacker,
            PUSH_ATTEMPT_STAMINA_COST,
            "attempting a Push",
        )
        spend_stamina_with_log(
            state,
            defender,
            GUTS_DEFENSE_STAMINA_COST,
            "defending with Tremendous Machine",
        )
        apply_push_penalty(
            state,
            attacker,
            stamina_amount=POWER_VS_GUTS_ATTACKER_EXTRA_STAMINA["overwhelming"],
            rushed_chance=POWER_VS_GUTS_ATTACKER_RUSHED_CHANCES["overwhelming"],
            stamina_reason=(
                "losing an automatic overwhelming contest against "
                "Tremendous Machine"
            ),
            stun_turns=POWER_VS_GUTS_ATTACKER_OVERWHELMING_STUN_TURNS,
        )
        add_public_event(
            state,
            f"{defender.display_name}'s Tremendous Machine swept aside "
            f"{attacker.display_name}'s Push with an overwhelming defensive win.",
            category="interactions",
        )
        defender_result = perform_selected_action(
            state,
            defender,
            defender_action,
        )
        return {
            "attacker_won": False,
            "automatic_defense": True,
            "severity": "overwhelming",
            "defender_acted": True,
            "defender_result": defender_result,
        }
    push_attempt = roll_push_attempt(attacker, defender, state)
    attacker.last_action_succeeded = push_attempt["succeeded"]
    if not push_attempt["succeeded"]:
        if push_attempt["failed_wit"]:
            failure_text = f"{attacker.display_name} failed their Push Wit check."
        else:
            spend_stamina_with_log(
                state,
                attacker,
                PUSH_ATTEMPT_STAMINA_COST,
                "attempting a Push",
            )
            failure_text = (
                f"{attacker.display_name}'s Push missed "
                f"from {push_attempt['distance']:.1f}m away."
            )
        add_public_event(state, failure_text, category="interactions")
        add_private_event(
            state,
            attacker.owner_id,
            f"Push connection chance: {push_attempt['connection_chance'] * 100:.1f}%.",
        )
        defender_result = perform_selected_action(state, defender, defender_action)
        return {
            "attacker_won": False,
            "push_failed": True,
            "push_attempt": push_attempt,
            "defender_result": defender_result,
        }

    spend_stamina_with_log(
        state,
        attacker,
        PUSH_ATTEMPT_STAMINA_COST,
        "attempting a Push",
    )

    # A stunned defender cannot activate passive Guts. Resolve this as a fixed
    # dominant hit, but the existing stun already prevents their action.
    if defender.stunned_turns > 0:
        severity = UNDEFENDED_POWER_VS_GUTS_SEVERITY
        apply_push_penalty(
            state,
            defender,
            stamina_amount=(POWER_VS_GUTS_DEFENDER_EXTRA_STAMINA[severity]),
            rushed_chance=(POWER_VS_GUTS_DEFENDER_RUSHED_CHANCES[severity]),
            stamina_reason=(f"taking a {severity} undefended Push"),
        )
        movement = apply_push_movement(state, attacker)
        add_public_event(
            state,
            f"{defender.display_name} was stunned and "
            "could not defend against the Push.",
            category="interactions",
        )
        return {
            "attacker_won": True,
            "automatic_hit": True,
            "severity": severity,
            "winner_movement": movement,
            "defender_acted": False,
        }
    automatic_defense = _run_replacement_push_defense(
        defender,
        defender_action,
    )
    if automatic_defense:
        spend_stamina_with_log(
            state,
            defender,
            GUTS_DEFENSE_STAMINA_COST,
            "defending with Tremendous Machine",
        )
        severity = automatic_defense
        apply_push_penalty(
            state,
            attacker,
            stamina_amount=POWER_VS_GUTS_ATTACKER_EXTRA_STAMINA[severity],
            rushed_chance=POWER_VS_GUTS_ATTACKER_RUSHED_CHANCES[severity],
            stamina_reason=(
                f"losing an automatic {severity} contest against "
                "Tremendous Machine"
            ),
            stun_turns=(
                POWER_VS_GUTS_ATTACKER_OVERWHELMING_STUN_TURNS
                if severity == "overwhelming"
                else 0
            ),
        )
        add_public_event(
            state,
            f"{defender.display_name}'s Tremendous Machine overwhelmed "
            f"{attacker.display_name}'s Push with a {severity} defensive win.",
            category="interactions",
        )
        defender_result = perform_selected_action(
            state,
            defender,
            defender_action,
        )
        return {
            "attacker_won": False,
            "automatic_hit": False,
            "automatic_defense": True,
            "severity": severity,
            "defender_acted": True,
            "defender_result": defender_result,
        }
    # Passive Guts has an independent Wit check. Failing this check does not
    # cancel the defender's chosen action; it only removes the Guts contest.
    defender_guts_check = roll_action_success(
        defender.race_stats["wit"],
        state=state,
        uma=defender,
    )
    add_wit_unique_event(state, defender, defender_guts_check)
    if not defender_guts_check["succeeded"]:
        severity = UNDEFENDED_POWER_VS_GUTS_SEVERITY
        apply_push_penalty(
            state,
            defender,
            stamina_amount=(POWER_VS_GUTS_DEFENDER_EXTRA_STAMINA[severity]),
            rushed_chance=(POWER_VS_GUTS_DEFENDER_RUSHED_CHANCES[severity]),
            stamina_reason=(f"taking a {severity} undefended Push"),
        )
        movement = apply_push_movement(state, attacker)
        movement_multiplier = POWER_VS_GUTS_DEFENDER_MOVEMENT_MULTIPLIERS[severity]
        defender_result = perform_selected_action(
            state, defender, defender_action, movement_multiplier=movement_multiplier
        )
        add_public_event(
            state,
            f"{defender.display_name} failed to activate their Guts defense.",
            category="interactions",
        )
        return {
            "attacker_won": True,
            "automatic_hit": True,
            "severity": severity,
            "winner_movement": movement,
            "defender_guts_check": defender_guts_check,
            "defender_acted": True,
            "defender_result": defender_result,
        }
    # Successfully activating passive Guts always costs its flat Stamina cost.
    add_public_event(
        state,
        f"{defender.display_name} activated their Guts defense.",
        category="interactions",
    )
    spend_stamina_with_log(
        state, defender, GUTS_DEFENSE_STAMINA_COST, "defending with Guts"
    )
    contest = _defender_obey_contest(attacker, defender)
    if contest["first_wins"]:
        margin = roll_push_margin(
            attacker.race_stats["power"], defender.race_stats["guts"]
        )
        severity = margin["severity"]
        apply_push_penalty(
            state,
            defender,
            stamina_amount=(POWER_VS_GUTS_DEFENDER_EXTRA_STAMINA[severity]),
            rushed_chance=(POWER_VS_GUTS_DEFENDER_RUSHED_CHANCES[severity]),
            stamina_reason=(f"losing a {severity} Power-vs-Guts contest"),
        )
        movement = apply_push_movement(state, attacker)
        add_public_event(
            state,
            f"{attacker.display_name} broke through "
            f"{defender.display_name}'s Guts defense "
            f"with a {severity} win.",
            category="interactions",
        )
        if severity == "overwhelming":
            add_public_event(
                state,
                f"{defender.display_name} was completely stopped for the turn.",
                category="status",
            )
            defender_result = None
            defender_acted = False
        else:
            movement_multiplier = POWER_VS_GUTS_DEFENDER_MOVEMENT_MULTIPLIERS[severity]
            defender_result = perform_selected_action(
                state,
                defender,
                defender_action,
                movement_multiplier=movement_multiplier,
            )
            defender_acted = True
        return {
            "attacker_won": True,
            "automatic_hit": False,
            "contest": contest,
            "margin_ratio": margin["ratio"],
            "severity": severity,
            "winner_movement": movement,
            "defender_acted": defender_acted,
            "defender_result": defender_result,
        }
    # Defender wins the Guts contest. The Pusher already sacrificed normal
    # movement, so increasingly severe losses punish Stamina/status instead.
    margin = roll_push_margin(
        defender.race_stats["guts"], attacker.race_stats["power"]
    )
    severity = margin["severity"]
    minimum_severity = contest.get("minimum_defender_severity")
    if minimum_severity == "dominant" and severity in {"narrow", "clear"}:
        severity = "dominant"
    apply_push_penalty(
        state,
        attacker,
        stamina_amount=(POWER_VS_GUTS_ATTACKER_EXTRA_STAMINA[severity]),
        rushed_chance=(POWER_VS_GUTS_ATTACKER_RUSHED_CHANCES[severity]),
        stamina_reason=(f"losing a {severity} contest against Guts defense"),
        stun_turns=(
            POWER_VS_GUTS_ATTACKER_OVERWHELMING_STUN_TURNS
            if severity == "overwhelming"
            else 0
        ),
    )
    add_public_event(
        state,
        f"{defender.display_name} resisted "
        f"{attacker.display_name}'s Push "
        f"with a {severity} win.",
        category="interactions",
    )
    defender_result = perform_selected_action(state, defender, defender_action)
    return {
        "attacker_won": False,
        "automatic_hit": False,
        "contest": contest,
        "margin_ratio": margin["ratio"],
        "severity": severity,
        "defender_acted": True,
        "defender_result": defender_result,
    }


# =========================================================
# TURN RESOLUTION
# =========================================================


def actions_target_each_other(
    first_team_number,
    first_slot,
    first_action,
    second_team_number,
    second_slot,
    second_action,
):
    return (
        first_action.action_type == "push"
        and second_action.action_type == "push"
        and first_action.target_team == second_team_number
        and first_action.target_slot == second_slot
        and second_action.target_team == first_team_number
        and second_action.target_slot == first_slot
    )


def reduce_status_durations(state):
    for team in state.teams.values():
        for uma in team:
            if uma.rushed_turns <= 0:
                continue
            previous_turns = uma.rushed_turns
            uma.rushed_turns -= 1
            if previous_turns > 0 and uma.rushed_turns == 0:
                add_public_event(state, f"{uma.display_name} is no longer Rushed.")
                add_private_event(
                    state, uma.owner_id, f"{uma.display_name}'s Rushed status ended."
                )


def begin_turn_statuses(state):
    for team in state.teams.values():
        for uma in team:
            if uma.finished or uma.stunned_turns > 0:
                continue
            if attempt_rushed_status(uma):
                add_public_event(state, f"{uma.display_name} became Rushed.")
                add_private_event(
                    state,
                    uma.owner_id,
                    f"{uma.display_name} became Rushed for {uma.rushed_turns} turn(s).",
                )


def determine_turn_winner(state):
    finishers = [
        uma
        for team in state.teams.values()
        for uma in team
        if (uma.finished and uma.finish_turn == state.turn_number)
    ]
    if not finishers:
        return None
    for uma in finishers:
        if uma.finish_tiebreaker is None:
            uma.finish_tiebreaker = random.random()
    finishers.sort(
        key=lambda uma: (
            (uma.finish_fraction if uma.finish_fraction is not None else 1.0),
            uma.finish_tiebreaker,
        )
    )
    winner = finishers[0]
    state.completed = True
    state.winner_team = winner.team_number
    state.winner_owner_id = winner.owner_id
    state.winning_uma_slot = winner.team_slot
    state.winning_uma_name = winner.display_name
    add_public_event(
        state,
        f"🏆 {winner.display_name} wins the race for Team {winner.team_number}!",
    )
    return winner


def get_duel_passive(uma):
    """Return the strongest non-stacking Duel passive carried by an Uma."""
    definitions = []
    for definition in get_uma_unique_skills(uma):
        if definition and definition.metadata.get("duel_passive"):
            definitions.append(definition)
    if not definitions:
        return None
    return max(
        definitions,
        key=lambda definition: (
            float(definition.metadata.get("duel_range_meters", 0.0)),
            float(definition.metadata.get("nearby_stat_bonus", 0.0)),
        ),
    )


def get_duel_window(first, second):
    """Resolve the strongest eligible Duel window without adding effects."""
    definitions = [
        definition
        for uma in (first, second)
        if (definition := get_duel_passive(uma)) is not None
    ]
    duel_start_fraction = float(DUEL_START_RACE_FRACTION)
    duel_range = float(DUEL_RANGE_METERS)
    for definition in definitions:
        duel_start_fraction = min(
            duel_start_fraction,
            float(
                definition.metadata.get(
                    "duel_start_race_fraction",
                    DUEL_START_RACE_FRACTION,
                )
            ),
        )
        duel_range = max(
            duel_range,
            float(
                definition.metadata.get(
                    "duel_range_meters",
                    DUEL_RANGE_METERS,
                )
            ),
        )
    return {
        "start_race_fraction": duel_start_fraction,
        "range_meters": duel_range,
    }


def is_duel_eligible(state, first, second, first_action, second_action):
    if first_action.action_type != "run" or second_action.action_type != "run":
        return False
    if first.finished or second.finished:
        return False
    if first.stunned_turns > 0 or second.stunned_turns > 0:
        return False
    race_distance = float(state.conditions.distance_meters)
    duel_window = get_duel_window(first, second)
    duel_start = race_distance * duel_window["start_race_fraction"]
    if first.position < duel_start or second.position < duel_start:
        return False
    return get_distance_between(first, second) <= duel_window["range_meters"]


def build_duel_pairs(state, normalized_actions, excluded_slots):
    possible_pairs = []
    for first in state.teams[1]:
        first_key = (1, first.team_slot)
        if first_key in excluded_slots:
            continue
        first_action = normalized_actions[1][first.team_slot]
        for second in state.teams[2]:
            second_key = (2, second.team_slot)
            if second_key in excluded_slots:
                continue
            second_action = normalized_actions[2][second.team_slot]
            if not is_duel_eligible(state, first, second, first_action, second_action):
                continue
            distance_apart = get_distance_between(first, second)
            possible_pairs.append((distance_apart, first, second))
    possible_pairs.sort(key=lambda pair: pair[0])
    selected_pairs = []
    assigned_slots = set()
    for distance_apart, first, second in possible_pairs:
        first_key = (first.team_number, first.team_slot)
        second_key = (second.team_number, second.team_slot)
        if first_key in assigned_slots or second_key in assigned_slots:
            continue
        selected_pairs.append((first, second))
        assigned_slots.add(first_key)
        assigned_slots.add(second_key)
    return selected_pairs


def resolve_duel(state, first, second):
    add_public_event(
        state, f"{first.display_name} and {second.display_name} entered a Duel."
    )
    spend_stamina_with_log(state, first, DUEL_STAMINA_COST, "Dueling")
    spend_stamina_with_log(state, second, DUEL_STAMINA_COST, "Dueling")
    first_definition = _unique_definition(first, "run_replacement")
    second_definition = _unique_definition(second, "run_replacement")
    first_automatic = bool(
        first_definition
        and first_definition.metadata.get("automatic_duel_win")
        and getattr(first, "_using_run_replacement", False)
    )
    second_automatic = bool(
        second_definition
        and second_definition.metadata.get("automatic_duel_win")
        and getattr(second, "_using_run_replacement", False)
    )
    if first_automatic != second_automatic:
        contest = {
            "first_wins": first_automatic,
            "first_chance": 1.0 if first_automatic else 0.0,
            "second_chance": 0.0 if first_automatic else 1.0,
            "roll": None,
            "automatic": True,
        }
    else:
        first_value = max(0.0, float(first.race_stats["guts"]))
        second_value = max(0.0, float(second.race_stats["guts"]))
        total = first_value + second_value
        first_chance = 0.50 if total <= 0 else first_value / total
        if first_definition and getattr(first, "_using_run_replacement", False):
            first_chance += float(
                first_definition.metadata.get("duel_chance_bonus", 0.0)
            )
        if second_definition and getattr(second, "_using_run_replacement", False):
            first_chance -= float(
                second_definition.metadata.get("duel_chance_bonus", 0.0)
            )
        first_chance = clamp(first_chance, 0.05, 0.95)
        roll = random.random()
        contest = {
            "first_wins": roll < first_chance,
            "first_chance": first_chance,
            "second_chance": 1.0 - first_chance,
            "roll": roll,
            "automatic": False,
        }
    if contest["first_wins"]:
        winner = first
        loser = second
    else:
        winner = second
        loser = first
    distance_swing = float(winner.race_stats["power"]) / DUEL_POWER_DISTANCE_DIVISOR
    add_public_event(state, f"{winner.display_name} won the Duel.")
    add_public_event(
        state,
        f"{winner.display_name} gained "
        f"{distance_swing:.1f}m while "
        f"{loser.display_name} lost "
        f"{distance_swing:.1f}m.",
    )
    add_private_event(
        state,
        winner.owner_id,
        f"{winner.display_name} won a Duel and gained {distance_swing:.1f}m.",
    )
    add_private_event(
        state,
        loser.owner_id,
        f"{loser.display_name} lost a Duel and lost {distance_swing:.1f}m.",
    )
    return {
        "winner": winner,
        "loser": loser,
        "distance_swing": distance_swing,
        "contest": contest,
    }


def activate_duel_passive(state, uma, active_boosts):
    """Temporarily apply an Uma's passive when an actual Duel begins."""
    key = (uma.team_number, uma.team_slot)
    if key in active_boosts:
        return
    definition = get_duel_passive(uma)
    if definition is None:
        return
    passive_range = float(
        definition.metadata.get("duel_range_meters", DUEL_RANGE_METERS)
    )
    nearby = [
        racer
        for team in state.teams.values()
        for racer in team
        if racer is not uma
        and not racer.finished
        and get_distance_between(uma, racer) <= passive_range
    ]
    if not nearby:
        return
    bonus_per_racer = float(definition.metadata.get("nearby_stat_bonus", 0.0))
    multiplier = 1.0 + bonus_per_racer * len(nearby)
    for stat_name in ("power", "guts"):
        uma.race_stats[stat_name] *= multiplier
    active_boosts[key] = (uma, multiplier)
    boost_percent = int(round((multiplier - 1.0) * 100))
    activation_line = str(
        definition.metadata.get(
            "activation_line",
            "The crowd's excitement surges through every stride!",
        )
    )
    presentation = build_unique_skill_presentation(
        definition.skill_id,
        uma.display_name,
    )
    if presentation:
        presentation["description"] = (
            f"**{uma.display_name}:** “{activation_line}”\n\n"
            f"**{len(nearby)}** nearby "
            f"Umamusume{'s' if len(nearby) != 1 else ''} raised "
            f"Power and Guts by **{boost_percent}%** for this turn."
        )
        state.skill_presentations.append(presentation)
    add_public_event(
        state,
        f"{uma.display_name}'s {definition.name} activated: "
        f"{len(nearby)} nearby Umamusume raised Power and Guts "
        f"by {boost_percent}% for the turn.",
        category="interactions",
    )


def restore_duel_passives(active_boosts):
    for uma, multiplier in active_boosts.values():
        for stat_name in ("power", "guts"):
            uma.race_stats[stat_name] /= multiplier


def _obey_tier_for_race(state, uma, definition):
    boss_tier = int(definition.metadata.get("boss_tier", 0))
    if boss_tier and getattr(uma, "_boss_unique_skill_id", None):
        return boss_tier

    conditions = state.conditions
    venue = str(getattr(conditions, "venue", "") or "").strip().lower()
    surface = str(conditions.surface).lower()
    category = str(conditions.distance_category).lower()
    distance = int(conditions.distance_meters)
    if surface == "turf" and distance == 2400 and venue == "tokyo":
        return 4
    if surface == "turf" and category == "medium" and distance == 2400:
        return 3
    if surface == "turf" and category == "medium":
        return 2
    if category == "medium":
        return 1
    return 0


def _obey_position_targets(state, uma):
    opponents = [
        racer
        for racer in _all_racers(state)
        if racer.team_number != uma.team_number
        and not racer.finished
        and not getattr(racer, "_results_excluded", False)
    ]
    if not opponents:
        return []
    active_racers = [
        racer
        for racer in _all_racers(state)
        if not racer.finished and not getattr(racer, "_results_excluded", False)
    ]
    leading_position = max(
        (float(racer.position) for racer in active_racers),
        default=float(uma.position),
    )
    if float(uma.position) >= leading_position:
        return [
            racer
            for racer in opponents
            if 0.0 <= float(uma.position) - float(racer.position) <= 200.0
        ]
    return [
        racer
        for racer in opponents
        if abs(float(uma.position) - float(racer.position)) <= 400.0
    ]


def activate_obey_passives(state):
    """Attempt the once-per-race passive at the start of each eligible turn."""
    race_distance = float(state.conditions.distance_meters)
    for uma in _all_racers(state):
        definition = _obey_definition(uma)
        if (
            definition is None
            or uma.finished
            or getattr(uma, "_obey_used", False)
            or _obey_active(uma)
        ):
            continue
        tier = _obey_tier_for_race(state, uma, definition)
        if tier <= 0:
            continue
        activation_fraction = float(
            definition.metadata.get("activation_race_fraction", 0.50)
        )
        if float(uma.position) < race_distance * activation_fraction:
            continue
        targets = _obey_position_targets(state, uma)
        if not targets:
            continue

        is_boss = bool(getattr(uma, "_boss_unique_skill_id", None))
        activation_check = {
            "succeeded": True,
            "changed_by_unique": None,
        }
        if not is_boss:
            activation_check = roll_action_success(
                uma.race_stats["wit"],
                state=state,
                uma=uma,
            )
        if not activation_check["succeeded"]:
            add_wit_unique_event(state, uma, activation_check)
            add_public_event(
                state,
                f"{uma.display_name} could not find the opening for "
                f"{definition.name}.",
                category="status",
            )
            continue

        duration = int(definition.metadata.get("durations", {}).get(tier, tier))
        uma._obey_used = True
        uma._obey_active_tier = tier
        uma._obey_active_turns = duration
        uma._obey_debuff_targets = {
            _racer_key(target) for target in targets
        }
        presentation = build_unique_skill_presentation(
            definition.skill_id,
            uma.display_name,
        )
        if presentation:
            activation_line = str(
                definition.metadata.get(
                    "activation_line",
                    "I've found the one winning path.",
                )
            )
            presentation["description"] = (
                f"**{uma.display_name}:** “{activation_line}”\n\n"
                f"**Tier {tier}** activated for **{duration} turn"
                f"{'s' if duration != 1 else ''}**."
            )
            state.skill_presentations.append(presentation)
        add_public_event(
            state,
            f"{uma.display_name} activated {definition.name} at Tier {tier}.",
            category="status",
        )


def reduce_obey_passive_durations(state):
    for uma in _all_racers(state):
        turns = int(getattr(uma, "_obey_active_turns", 0))
        if turns <= 0:
            continue
        turns -= 1
        uma._obey_active_turns = turns
        if turns == 0:
            definition = _obey_definition(uma)
            if definition:
                add_public_event(
                    state,
                    f"{uma.display_name}'s {definition.name} ended.",
                    category="status",
                )


def _active_racers(state):
    return [
        racer
        for racer in _all_racers(state)
        if not racer.finished and not getattr(racer, "_results_excluded", False)
    ]


def _leading_position(state):
    return max(
        (float(racer.position) for racer in _active_racers(state)),
        default=0.0,
    )


def _activate_a_perfect_victory(state, uma, definition):
    if getattr(uma, "_perfect_used", False) or uma.finished:
        return
    race_distance = float(state.conditions.distance_meters)
    required_fraction = float(
        definition.metadata.get("activation_race_fraction", 0.55)
    )
    if float(uma.position) < race_distance * required_fraction:
        return
    if (
        _leading_position(state) - float(uma.position)
        > float(definition.metadata.get("activation_range", 400.0))
    ):
        return
    is_boss = getattr(uma, "_boss_unique_skill_id", None) == definition.skill_id
    if not is_boss:
        check = roll_action_success(uma.race_stats["wit"], state=state, uma=uma)
        add_wit_unique_event(state, uma, check)
        if not check["succeeded"]:
            add_public_event(
                state,
                f"{uma.display_name} could not find the perfect path this turn.",
                category="status",
            )
            return
    multiplier = 1.0
    if is_boss:
        multiplier = 1.0 + float(
            definition.metadata.get("power_guts_bonus", 0.0)
        )
        for stat_name in ("power", "guts"):
            uma.race_stats[stat_name] *= multiplier
    else:
        multiplier = 1.0 + float(definition.metadata.get("guts_bonus", 0.0))
        uma.race_stats["guts"] *= multiplier
    uma._perfect_used = True
    uma._perfect_active = True
    uma._perfect_active_age = 0
    uma._perfect_stat_multiplier = multiplier
    uma._perfect_duration = (
        None if is_boss else int(definition.metadata.get("durations", 3))
    )
    presentation = build_unique_skill_presentation(
        definition.skill_id,
        uma.display_name,
    )
    if presentation:
        line = str(definition.metadata.get("activation_line") or "")
        presentation["description"] = f"**{uma.display_name}:** “{line}”"
        state.skill_presentations.append(presentation)
    add_public_event(
        state,
        f"{uma.display_name} activated {definition.name}.",
        category="status",
    )


def _update_a_perfect_victory(state, uma):
    definition = _unique_definition(uma, "a_perfect_victory")
    if definition is None:
        return
    if not getattr(uma, "_perfect_active", False):
        _activate_a_perfect_victory(state, uma, definition)
    if not getattr(uma, "_perfect_active", False):
        return
    behind = float(uma.position) < _leading_position(state)
    uma._perfect_behind_bonus = (
        float(definition.metadata.get("behind_bonus", 0.0)) if behind else 0.0
    )


def _finish_perfect_turn(state, uma):
    if not getattr(uma, "_perfect_active", False):
        return
    uma._perfect_active_age = int(getattr(uma, "_perfect_active_age", 0)) + 1
    duration = getattr(uma, "_perfect_duration", None)
    if duration is None or uma._perfect_active_age < int(duration):
        return
    definition = _unique_definition(uma, "a_perfect_victory")
    multiplier = float(getattr(uma, "_perfect_stat_multiplier", 1.0))
    if getattr(uma, "_boss_unique_skill_id", None) == "a_perfect_victory":
        for stat_name in ("power", "guts"):
            uma.race_stats[stat_name] /= multiplier
    else:
        uma.race_stats["guts"] /= multiplier
    uma._perfect_active = False
    if definition:
        add_public_event(
            state,
            f"{uma.display_name}'s {definition.name} ended.",
            category="status",
        )


def _consume_rest_nowhere_early_power(uma):
    uses = int(
        getattr(uma, "_rest_nowhere_early_power_uses", 0)
    )
    uses += 1
    uma._rest_nowhere_early_power_uses = uses
    uma._rest_nowhere_early_power_fraction = 0.0
    return uses


def _prepare_rest_nowhere(state, uma, definition):
    race_distance = float(state.conditions.distance_meters)
    leader = _leading_position(state)
    outside_first = float(uma.position) < leader
    before_late_race = (
        float(uma.position) < race_distance * 0.80
    )

    early_power_uses = int(
        getattr(
            uma,
            "_rest_nowhere_early_power_uses",
            0,
        )
    )
    early_power_limit = int(
        definition.metadata.get(
            "early_power_use_limit",
            0,
        )
    )
    early_power_available = (
        early_power_limit <= 0
        or early_power_uses < early_power_limit
    )

    # This must run every turn, including after the passive has activated.
    uma._rest_nowhere_early_power_fraction = (
        float(
            definition.metadata.get(
                "early_power_fraction",
                0.0,
            )
        )
        if (
            not uma.finished
            and outside_first
            and before_late_race
            and early_power_available
        )
        else 0.0
    )

    # Everything below this point is the one-time passive activation.
    if (
        getattr(uma, "_rest_nowhere_active", False)
        or uma.finished
    ):
        return

    uma._rest_nowhere_active = True
    uma._rest_nowhere_marks = set()

    presentation = build_unique_skill_presentation(
        definition.skill_id,
        uma.display_name,
    )
    if presentation:
        line = str(
            definition.metadata.get(
                "activation_line",
                "",
            )
        )
        presentation["description"] = (
            f"**{uma.display_name}:** “{line}”"
        )
        state.skill_presentations.append(presentation)

    add_public_event(
        state,
        f"{uma.display_name} activated {definition.name}.",
        category="status",
    )


def _update_rest_nowhere_marks(state, uma):
    definition = _unique_definition(uma, "rest_nowhere")
    if definition is None or not getattr(uma, "_rest_nowhere_active", False):
        return
    marks = set(getattr(uma, "_rest_nowhere_marks", set()))
    previous_marks = set(marks)
    mark_distance = float(definition.metadata.get("mark_distance", 0.0))
    all_opponents = [
        racer
        for racer in _all_racers(state)
        if racer.team_number != uma.team_number
        and not getattr(racer, "_results_excluded", False)
    ]
    opponents = [
        racer
        for racer in all_opponents
        if not racer.finished
    ]
    opponent_keys = {_racer_key(racer) for racer in opponents}
    marks.intersection_update(opponent_keys)
    for opponent in opponents:
        key = _racer_key(opponent)
        signed_gap = float(uma.position) - float(opponent.position)
        if signed_gap > mark_distance:
            marks.add(key)
        else:
            marks.discard(key)
    uma._rest_nowhere_marks = marks
    opponents_by_key = {_racer_key(racer): racer for racer in all_opponents}
    boss_source = (
        getattr(uma, "_boss_unique_skill_id", None) == "the_rest_nowhere"
    )
    source_key = _racer_key(uma)
    for opponent in all_opponents:
        sources = dict(
            getattr(opponent, "_rest_nowhere_boss_sources", {})
        )
        if boss_source and _racer_key(opponent) in marks:
            sources[source_key] = (
                float(
                    definition.metadata.get(
                        "marked_speed_multiplier",
                        1.0,
                    )
                ),
                float(
                    definition.metadata.get(
                        "marked_stamina_cost_multiplier",
                        1.0,
                    )
                ),
            )
        else:
            sources.pop(source_key, None)
        opponent._rest_nowhere_boss_sources = sources
    color = int(definition.metadata.get("presentation_color", 15844367))
    for key in sorted(marks - previous_marks):
        opponent = opponents_by_key.get(key)
        if opponent is None:
            continue
        add_public_event(
            state,
            f"{opponent.display_name} was marked Nowhere by "
            f"{uma.display_name}.",
            category="status",
        )
        state.skill_presentations.append(
            {
                "title": "🔚 Marked Nowhere",
                "description": (
                    f"**{opponent.display_name}** has fallen behind "
                    f"**{uma.display_name}** and been marked **Nowhere**."
                    + (
                        "\nSpeed is reduced by **5%** and Stamina consumption "
                        "is increased by **5%** while the mark remains."
                        if boss_source
                        else ""
                    )
                ),
                "skill_name": definition.name,
                "color": color,
                "rapid": True,
                "delay": 0.18,
            }
        )
    for key in sorted(previous_marks - marks):
        opponent = opponents_by_key.get(key)
        if opponent is None:
            continue
        add_public_event(
            state,
            f"{opponent.display_name} escaped Nowhere by closing to within "
            f"{mark_distance:g}m of {uma.display_name}.",
            category="status",
        )


def activate_world_boss_passives(state):
    for uma in _active_racers(state):
        _update_a_perfect_victory(state, uma)
        definition = _unique_definition(uma, "rest_nowhere")
        if definition is not None:
            _prepare_rest_nowhere(state, uma, definition)
            _update_rest_nowhere_marks(state, uma)


def finish_world_boss_passive_turn(state):
    for uma in _active_racers(state):
        _update_rest_nowhere_marks(state, uma)
        _finish_perfect_turn(state, uma)


def resolve_turn(state, team_one_actions, team_two_actions):
    stunned_at_turn_start = {
        (uma.team_number, uma.team_slot)
        for team in state.teams.values()
        for uma in team
        if uma.stunned_turns > 0
    }
    if state.completed:
        raise ValueError("The race has already ended.")
    state.event_log = []
    state.private_event_logs = {
        int(uma.owner_id): [] for team in state.teams.values() for uma in team
    }
    state.skill_presentations = []
    turn_start_positions = {
        f"{uma.team_number}:{uma.team_slot}": float(uma.position)
        for uma in _all_racers(state)
    }
    activate_obey_passives(state)
    activate_world_boss_passives(state)
    normalized_actions = {
        1: validate_team_actions(state, 1, team_one_actions),
        2: validate_team_actions(state, 2, team_two_actions),
    }
    begin_turn_statuses(state)
    resolved_slots = set()
    # First resolve direct Power-vs-Power clashes.
    for first_slot in _team_slots(state, 1):
        first_action = normalized_actions[1][first_slot]
        if first_action.action_type != "push":
            continue
        second_slot = first_action.target_slot
        if second_slot is None:
            continue
        second_action = normalized_actions[2][second_slot]
        if actions_target_each_other(
            first_team_number=1,
            first_slot=first_slot,
            first_action=first_action,
            second_team_number=2,
            second_slot=second_slot,
            second_action=second_action,
        ):
            first_uma = get_uma(state, 1, first_slot)
            second_uma = get_uma(state, 2, second_slot)
            first_attempt = roll_push_attempt(first_uma, second_uma, state)
            second_attempt = roll_push_attempt(second_uma, first_uma, state)
            if first_attempt["succeeded"] and second_attempt["succeeded"]:
                resolve_power_vs_power(state, first_uma, second_uma)
            elif first_attempt["succeeded"] and not second_attempt["succeeded"]:
                resolve_unopposed_power_vs_power(
                    state, first_uma, second_uma, second_attempt
                )
            elif second_attempt["succeeded"] and not first_attempt["succeeded"]:
                resolve_unopposed_power_vs_power(
                    state, second_uma, first_uma, first_attempt
                )
            else:
                if not first_attempt["failed_wit"]:
                    spend_stamina_with_log(
                        state,
                        first_uma,
                        PUSH_ATTEMPT_STAMINA_COST,
                        "attempting a Push",
                    )

                if not second_attempt["failed_wit"]:
                    spend_stamina_with_log(
                        state,
                        second_uma,
                        PUSH_ATTEMPT_STAMINA_COST,
                        "attempting a Push",
                    )

                add_public_event(
                    state,
                    f"Both {first_uma.display_name} and "
                    f"{second_uma.display_name} failed "
                    "to connect their Pushes.",
                    category="interactions",
                )
            resolved_slots.add((1, first_slot))
            resolved_slots.add((2, second_slot))
    # Resolve remaining pushes against running defenders.
    for team_number in (1, 2):
        enemy_team_number = 2 if team_number == 1 else 1
        for team_slot in _team_slots(state, team_number):
            slot_key = (team_number, team_slot)
            if slot_key in resolved_slots:
                continue
            action = normalized_actions[team_number][team_slot]
            if action.action_type != "push":
                continue
            attacker = get_uma(state, team_number, team_slot)
            defender = get_uma(state, action.target_team, action.target_slot)
            defender_key = (action.target_team, action.target_slot)
            defender_action = normalized_actions[enemy_team_number][action.target_slot]
            # A target already resolved in another collision
            # cannot be resolved a second time.
            if defender_key in resolved_slots:
                spend_stamina(attacker, PUSH_ATTEMPT_STAMINA_COST)
                add_public_event(
                    state,
                    f"{attacker.display_name} could not "
                    "complete their Push because the "
                    "target was already involved in "
                    "another collision.",
                )
                resolved_slots.add(slot_key)
                continue
            resolve_power_vs_guts(state, attacker, defender, defender_action)
            resolved_slots.add(slot_key)
            resolved_slots.add(defender_key)
    # Resolve Power-vs-Power clashes.
    # Resolve remaining Rushes.
    # =====================================================
    # PRE-ROLL REMAINING RUN ACTIONS
    # =====================================================
    run_checks = {}
    duel_adjustments = {}
    for team_number in (1, 2):
        for team_slot in _team_slots(state, team_number):
            slot_key = (team_number, team_slot)
            if slot_key in resolved_slots:
                continue
            action = normalized_actions[team_number][team_slot]
            if action.action_type != "run":
                continue
            uma = get_uma(state, team_number, team_slot)
            forced_check = getattr(uma, "_forced_run_check", None)
            run_checks[slot_key] = (
                dict(forced_check)
                if forced_check is not None
                else roll_run_check(uma, state)
            )
            if hasattr(uma, "_forced_run_check"):
                delattr(uma, "_forced_run_check")
    # =====================================================
    # RESOLVE DUELS
    # =====================================================
    duel_pairs = build_duel_pairs(state, normalized_actions, resolved_slots)
    passive_boosts = {}
    for first, second in duel_pairs:
        first_key = (first.team_number, first.team_slot)
        second_key = (second.team_number, second.team_slot)
        first_check = run_checks.get(first_key)
        second_check = run_checks.get(second_key)
        if first_check is None or second_check is None:
            continue
        if not (first_check["succeeded"] and second_check["succeeded"]):
            continue
        activate_duel_passive(state, first, passive_boosts)
        activate_duel_passive(state, second, passive_boosts)
        duel_result = resolve_duel(state, first, second)
        winner = duel_result["winner"]
        loser = duel_result["loser"]
        swing = float(duel_result["distance_swing"])
        winner_key = (winner.team_number, winner.team_slot)
        loser_key = (loser.team_number, loser.team_slot)
        duel_adjustments[winner_key] = swing
        duel_adjustments[loser_key] = -swing
    # =====================================================
    # RESOLVE REMAINING RUN AND RECOVER ACTIONS
    # =====================================================
    for team_number in (1, 2):
        for team_slot in _team_slots(state, team_number):
            slot_key = (team_number, team_slot)
            if slot_key in resolved_slots:
                continue
            uma = get_uma(state, team_number, team_slot)
            action = normalized_actions[team_number][team_slot]
            if uma.finished:
                continue
            if uma.stunned_turns > 0 and action.action_type != "recover":
                add_public_event(
                    state, f"{uma.display_name} was stunned and could not act."
                )
                add_private_event(
                    state,
                    uma.owner_id,
                    f"{uma.display_name} could not Run or Push while stunned.",
                )
                continue
            if action.action_type == "run":
                movement_multiplier = float(
                    getattr(uma, "_next_run_movement_multiplier", 1.0)
                )
                if hasattr(uma, "_next_run_movement_multiplier"):
                    delattr(uma, "_next_run_movement_multiplier")
                perform_run(
                    state,
                    uma,
                    action_check=(run_checks.get(slot_key)),
                    duel_distance_adjustment=(duel_adjustments.get(slot_key, 0.0)),
                    movement_multiplier=movement_multiplier,
                )
            elif action.action_type == "recover":
                perform_recover(state, uma)
    for team in state.teams.values():
        for uma in team:
            key = (uma.team_number, uma.team_slot)
            if key in stunned_at_turn_start and uma.stunned_turns > 0:
                uma.stunned_turns -= 1
    reduce_status_durations(state)
    reduce_obey_passive_durations(state)
    finish_world_boss_passive_turn(state)
    state.position_history[state.turn_number] = {
        f"{uma.team_number}:{uma.team_slot}": {
            "start": turn_start_positions[f"{uma.team_number}:{uma.team_slot}"],
            "end": float(uma.position),
        }
        for uma in _all_racers(state)
    }
    determine_turn_winner(state)
    restore_duel_passives(passive_boosts)
    state.turn_number += 1
    return state


# =========================================================
# SERIALIZATION
# =========================================================


def race_state_to_dict(state):
    return {
        "conditions": {
            "surface": state.conditions.surface,
            "distance_category": state.conditions.distance_category,
            "distance_meters": state.conditions.distance_meters,
            "bonus_stats": list(state.conditions.bonus_stats),
            "race_name": state.conditions.race_name,
            "venue": state.conditions.venue,
        },
        "turn_number": state.turn_number,
        "completed": state.completed,
        "winner_team": state.winner_team,
        "winner_owner_id": state.winner_owner_id,
        "winning_uma_slot": state.winning_uma_slot,
        "winning_uma_name": state.winning_uma_name,
        "event_log": list(state.event_log),
        "private_event_logs": {
            str(owner_id): list(events)
            for owner_id, events in state.private_event_logs.items()
        },
        "teams": {
            str(team_number): [
                {
                    "owner_id": uma.owner_id,
                    "team_number": uma.team_number,
                    "team_slot": uma.team_slot,
                    "trainee_card_id": uma.trainee_card_id,
                    "display_name": uma.display_name,
                    "current_stars": uma.current_stars,
                    "build_stats": uma.build_stats,
                    "aptitudes": uma.aptitudes,
                    "mood": uma.mood,
                    "mood_modifier": uma.mood_modifier,
                    "race_stats": uma.race_stats,
                    "support_snapshot": uma.support_snapshot,
                    "position": uma.position,
                    "stamina_maximum": uma.stamina_maximum,
                    "stamina_remaining": uma.stamina_remaining,
                    "exhausted_announced": uma.exhausted_announced,
                    "stunned_turns": uma.stunned_turns,
                    "rushed_turns": uma.rushed_turns,
                    "late_start": uma.late_start,
                    "finished": uma.finished,
                    "finish_turn": uma.finish_turn,
                    "finish_position": uma.finish_position,
                    "finish_fraction": uma.finish_fraction,
                    "finish_tiebreaker": uma.finish_tiebreaker,
                    "collision_rush_bonus": uma.collision_rush_bonus,
                    "last_action": uma.last_action,
                    "last_action_succeeded": uma.last_action_succeeded,
                }
                for uma in team
            ]
            for team_number, team in state.teams.items()
        },
        "position_history": state.position_history,
    }
