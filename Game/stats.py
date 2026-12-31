import json
import os
import random
from collections.abc import Mapping

from gacha.gacha_names import build_support_name_lookup, get_trainee_display_name

from .database import database_connection, utc_now_string
from .game_config import (
    BASE_MOOD_WEIGHTS,
    MAX_STAT,
    MLB_SSR_PAL_MOOD_WEIGHTS,
    MLB_SSR_SUPPORT_EFFECTS,
    MOOD_STAT_MODIFIERS,
    SUPPORT_STRENGTH_MULTIPLIERS,
)
from .held_items import (
    apply_held_item_effects,
)
from .scenario_links import is_scenario_linked, load_scenario_linked_cards, scenario_multiplier

STAT_NAMES = ("speed", "stamina", "power", "guts", "wit")


SUPPORT_TYPE_NUMBER_MAP = {
    1: "speed",
    2: "stamina",
    3: "power",
    4: "guts",
    5: "wit",
    6: "pal",
    7: "group",
}


def load_raw_trainee_cards():
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    gacha_data_directory = os.environ.get(
        "UMACLUB_GACHA_DATA_DIR",
        os.path.join(project_root, "Gacha Data"),
    )
    path = os.path.join(gacha_data_directory, "character-cards.json")
    with open(path, encoding="utf-8") as file:
        cards = json.load(file)
    return {int(card["card_id"]): card for card in cards}


def normalize_support_type(support_data):
    if not isinstance(support_data, Mapping):
        return "unknown"
    raw_type = support_data.get("type")
    if raw_type is None:
        raw_type = support_data.get("support_type")
    if raw_type is None:
        raw_type = support_data.get("command")
    if isinstance(raw_type, int):
        return SUPPORT_TYPE_NUMBER_MAP.get(raw_type, "unknown")
    normalized = str(raw_type or "").strip().lower()
    aliases = {
        "speed": "speed",
        "stamina": "stamina",
        "power": "power",
        "guts": "guts",
        "wit": "wit",
        "wisdom": "wit",
        "intelligence": "wit",
        "friend": "pal",
        "pal": "pal",
        "group": "group",
    }
    return aliases.get(normalized, normalized or "unknown")


def get_character_id(card_data_or_id):
    # If a card ID was passed, look up its data first.
    if isinstance(card_data_or_id, (int, str)):
        try:
            card_id = int(card_data_or_id)
        except (TypeError, ValueError):
            return None
        trainee_lookup = load_raw_trainee_cards()
        card_data = trainee_lookup.get(card_id)
    else:
        card_data = card_data_or_id
    if not isinstance(card_data, dict):
        return None
    possible_keys = ("char_id", "chara_id", "character_id")
    for key in possible_keys:
        value = card_data.get(key)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
    return None


def calculate_star_stats(trainee_data, current_stars, base_stars):
    base_stats = trainee_data.get("base_stats", [])
    five_star_stats = trainee_data.get("five_star_stats", [])
    if len(base_stats) < 5 or len(five_star_stats) < 5:
        raise ValueError("The trainee does not have complete base-stat information.")
    current_stars = int(current_stars)
    base_stars = int(base_stars)
    if current_stars < base_stars:
        raise ValueError(
            "Current stars cannot be lower than the trainee's base rarity."
        )
    if current_stars > 5:
        raise ValueError("Current stars cannot exceed 5.")
    upgrades_required = 5 - base_stars
    calculated_stats = {}
    for index, stat_name in enumerate(STAT_NAMES):
        base_value = float(base_stats[index])
        five_star_value = float(five_star_stats[index])
        if upgrades_required <= 0:
            current_value = five_star_value
        else:
            increase_per_star = (five_star_value - base_value) / upgrades_required
            stars_gained = current_stars - base_stars
            current_value = base_value + stars_gained * increase_per_star
        calculated_stats[stat_name] = current_value
    return calculated_stats


def get_stat_bonus_percentages(trainee_data):
    raw_bonuses = trainee_data.get("stat_bonus", [])
    bonuses = {}
    for index, stat_name in enumerate(STAT_NAMES):
        if index < len(raw_bonuses):
            try:
                bonuses[stat_name] = float(raw_bonuses[index])
            except (TypeError, ValueError):
                bonuses[stat_name] = 0.0
        else:
            bonuses[stat_name] = 0.0
    return bonuses


def get_support_base_effect(support_type):
    effect = MLB_SSR_SUPPORT_EFFECTS.get(support_type, {})
    return {stat_name: float(effect.get(stat_name, 0)) for stat_name in STAT_NAMES}


def get_support_strength_multiplier(rarity, limit_break):
    try:
        rarity = int(rarity)
        limit_break = int(limit_break)
    except (TypeError, ValueError):
        raise ValueError("Invalid support rarity or limit break.")
    rarity_table = SUPPORT_STRENGTH_MULTIPLIERS.get(rarity)
    if rarity_table is None:
        raise ValueError(f"Unsupported support rarity: {rarity}")
    multiplier = rarity_table.get(limit_break)
    if multiplier is None:
        raise ValueError("Support limit break must be between 0 and 4.")
    return float(multiplier)


def calculate_support_effect(
    support_data,
    limit_break,
    trainee_stat_bonuses,
    support_id=None,
    pal_allocation=None,
    *, scenario_linked=None,
):
    rarity = int(support_data.get("rarity", 0))
    support_type = normalize_support_type(support_data)
    linked = scenario_linked
    if linked is None:
        linked = support_id is not None and is_scenario_linked(support_id)
    # Pal allocations are raw support gains. Trainee growth rates apply just
    # like they do for other support-card stat effects; the final player-stat
    # cap is applied after all support effects are combined.
    if support_type == "pal":
        allocation = dict(pal_allocation or {})
        return {
            stat_name: (
                float(allocation.get(stat_name, 0.0))
                * (1.0 + float(trainee_stat_bonuses.get(stat_name, 0.0)) / 100.0)
            )
            for stat_name in STAT_NAMES
        }
    multiplier = get_support_strength_multiplier(rarity, limit_break)
    base_effect = get_support_base_effect(support_type)
    adjusted_effect = {}
    for stat_name in STAT_NAMES:
        scaled_value = (
            base_effect[stat_name]
            * multiplier
            * scenario_multiplier(support_type, linked)
        )
        trainee_bonus_percent = float(trainee_stat_bonuses.get(stat_name, 0))
        adjusted_effect[stat_name] = scaled_value * (
            1.0 + trainee_bonus_percent / 100.0
        )
    return adjusted_effect


def calculate_combined_pal_strength(support_entries):
    individual_strengths = []
    for support_entry in support_entries:
        support_data = support_entry.get("support_data", {})
        support_type = normalize_support_type(support_data)
        if support_type != "pal":
            continue
        rarity = support_data.get("rarity", 0)
        limit_break = support_entry.get("limit_break", 0)
        strength = get_support_strength_multiplier(rarity, limit_break)
        if support_entry.get("scenario_linked"):
            strength *= 2.0
        strength = max(0.0, min(2.0, strength))
        individual_strengths.append(strength)
    if not individual_strengths:
        return 0.0
    # Diminishing returns:
    #
    # combined = 1 - product(1 - each strength)
    #
    # Two 60% Pal cards:
    # 1 - (0.40 Ã— 0.40) = 84%
    #
    # One MLB Pal reaches 100% of the target distribution,
    # but never makes Great mood guaranteed.
    remaining_uncovered = 1.0
    for strength in individual_strengths:
        remaining_uncovered *= 1.0 - strength
    combined_strength = 1.0 - remaining_uncovered
    # Scenario-linked Pal cards may push beyond the ordinary MLB target.
    bonus = sum(
        max(0.0, float(entry.get("scenario_linked", False)))
        for entry in support_entries
    )
    if bonus:
        combined_strength += 0.5 * bonus
    return max(0.0, min(1.5, combined_strength))


def roll_mood(mood_distribution):
    mood_names = list(mood_distribution.keys())
    mood_weights = [mood_distribution[mood_name] for mood_name in mood_names]
    selected_mood = random.choices(population=mood_names, weights=mood_weights, k=1)[0]
    return {
        "mood": selected_mood,
        "display_name": selected_mood.title(),
        "stat_modifier": float(MOOD_STAT_MODIFIERS[selected_mood]),
    }


def build_mood_distribution(pal_strength):
    pal_strength = max(0.0, min(1.0, float(pal_strength)))
    mood_weights = {}
    for mood_name in ("awful", "bad", "normal", "good", "great"):
        base_weight = float(BASE_MOOD_WEIGHTS[mood_name])
        maximum_pal_weight = float(MLB_SSR_PAL_MOOD_WEIGHTS[mood_name])
        interpolated_weight = (
            base_weight + (maximum_pal_weight - base_weight) * pal_strength
        )
        mood_weights[mood_name] = max(0.0, interpolated_weight)
    total_weight = sum(mood_weights.values())
    if total_weight <= 0:
        raise ValueError("Mood distribution has no valid weight.")
    # Normalize to exactly 100%.
    normalized = {
        mood_name: weight / total_weight * 100.0
        for mood_name, weight in mood_weights.items()
    }
    return normalized


def calculate_uma_stats(user_id, team_slot):
    user_id = int(user_id)
    team_slot = int(team_slot)
    trainee_lookup = load_raw_trainee_cards()
    support_lookup = build_support_name_lookup()
    # A single statement gives a consistent snapshot of the equipped trainee,
    # inventory, deck, Pal allocation and both held slots.
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT t.trainee_card_id, i.current_stars, i.base_stars,
                   d.deck_slot, d.support_id, d.limit_break,
                   p.support_id AS pal_id, p.speed AS pal_speed, p.stamina AS pal_stamina,
                   p.power AS pal_power, p.guts AS pal_guts, p.wit AS pal_wit,
                   h.slot_number AS held_slot, h.item_key, h.item_data
            FROM teams t
            LEFT JOIN trainee_inventory i
                ON i.user_id=t.user_id AND i.card_id=t.trainee_card_id
            LEFT JOIN support_decks d
                ON d.user_id=t.user_id AND d.team_slot=t.slot_number AND d.support_id IS NOT NULL
            LEFT JOIN pal_support_allocations p
                ON p.user_id=d.user_id AND p.team_slot=d.team_slot
                AND p.deck_slot=d.deck_slot AND p.support_id=d.support_id
            LEFT JOIN trainee_held_items h
                ON h.user_id=t.user_id AND h.card_id=t.trainee_card_id
            WHERE t.user_id=? AND t.slot_number=?
            ORDER BY d.deck_slot, h.slot_number
            """,
            (user_id, team_slot),
        ).fetchall()
    if not rows or rows[0]["trainee_card_id"] is None:
        return None
    trainee_card_id = int(rows[0]["trainee_card_id"])
    if rows[0]["current_stars"] is None:
        raise ValueError("The equipped trainee is not present in the inventory.")
    support_rows = {int(row["deck_slot"]): row for row in rows if row["support_id"] is not None}
    held_items = {int(row["held_slot"]): {"item_key":row["item_key"], "item_data":row["item_data"]}
                  for row in rows if row["held_slot"] is not None}
    trainee_data = trainee_lookup.get(trainee_card_id)
    if trainee_data is None:
        raise ValueError("The trainee could not be found in the GameTora data.")
    display_name = get_trainee_display_name(trainee_data)
    current_stars = int(rows[0]["current_stars"])
    base_stars = int(rows[0]["base_stars"])
    scenario_cards = load_scenario_linked_cards() if support_rows else set()
    star_interpolation = get_star_interpolation_details(trainee_data, base_stars)
    calculated_stats = calculate_star_stats(
        trainee_data=trainee_data, current_stars=current_stars, base_stars=base_stars
    )
    stat_bonuses = get_stat_bonus_percentages(trainee_data)
    support_breakdown = []
    pal_support_entries = []
    for support_row in support_rows.values():
        support_id = int(support_row["support_id"])
        limit_break = int(support_row["limit_break"])
        support_data = support_lookup.get(support_id)
        if support_data is None:
            continue
        support_type = normalize_support_type(support_data)
        linked = support_id in scenario_cards
        if support_type == "pal":
            pal_support_entries.append(
                {
                    "support_data": support_data,
                    "limit_break": limit_break,
                    "support_id": support_id,
                    "scenario_linked": linked,
                }
            )
        pal_allocation = None
        if support_type == "pal" and support_row["pal_id"] is not None:
            pal_allocation = {stat: int(support_row[f"pal_{stat}"]) for stat in STAT_NAMES}
        effect = calculate_support_effect(
            support_data=support_data,
            limit_break=limit_break,
            trainee_stat_bonuses=stat_bonuses,
            support_id=support_id,
            pal_allocation=pal_allocation, scenario_linked=linked,
        )
        for stat_name in STAT_NAMES:
            calculated_stats[stat_name] += effect[stat_name]
        support_breakdown.append(
            {
                "deck_slot": int(support_row["deck_slot"]),
                "support_id": support_id,
                "display_name": support_data.get(
                    "display_name", f"Unknown Support ({support_id})"
                ),
                "support_type": support_type,
                "rarity": int(support_data.get("rarity", 0)),
                "limit_break": limit_break,
                "strength_multiplier": get_support_strength_multiplier(
                    support_data.get("rarity", 0), limit_break
                ),
                "effect": effect,
            }
        )
    pal_strength = calculate_combined_pal_strength(pal_support_entries)
    mood_distribution = build_mood_distribution(pal_strength)
    uncapped_stats = {
        stat_name: max(0.0, float(calculated_stats[stat_name]))
        for stat_name in STAT_NAMES
    }
    capped_stats = {
        stat_name: min(float(MAX_STAT), uncapped_stats[stat_name])
        for stat_name in STAT_NAMES
    }
    display_stats = {
        stat_name: int(round(capped_stats[stat_name])) for stat_name in STAT_NAMES
    }
    aptitudes = trainee_data.get("aptitude", [])
    relevant_aptitudes = {
        "turf": (aptitudes[0] if len(aptitudes) > 0 else "G"),
        "dirt": (aptitudes[1] if len(aptitudes) > 1 else "G"),
        "sprint": (aptitudes[2] if len(aptitudes) > 2 else "G"),
        "mile": (aptitudes[3] if len(aptitudes) > 3 else "G"),
        "medium": (aptitudes[4] if len(aptitudes) > 4 else "G"),
        "long": (aptitudes[5] if len(aptitudes) > 5 else "G"),
    }
    relevant_aptitudes = apply_held_item_effects(
        user_id=user_id,
        card_id=trainee_card_id,
        aptitudes=relevant_aptitudes, held_items=list(held_items.values()),
    )
    return {
        "user_id": user_id,
        "team_slot": team_slot,
        "trainee_card_id": trainee_card_id,
        "display_name": display_name,
        "current_stars": current_stars,
        "base_stars": base_stars,
        "exact_stats": capped_stats,
        "display_stats": display_stats,
        "uncapped_stats": uncapped_stats,
        # Compatibility with existing commands.
        "stats": display_stats,
        "stat_bonuses": stat_bonuses,
        "aptitudes": relevant_aptitudes,
        "supports": support_breakdown,
        "star_interpolation": star_interpolation,
        "pal_strength": pal_strength,
        "mood_distribution": mood_distribution,
    }


def cache_uma_stats(user_id, team_slot):
    result = calculate_uma_stats(user_id, team_slot)
    now = utc_now_string()
    if result is None:
        cached_stats = {"speed": 0, "stamina": 0, "power": 0, "guts": 0, "wit": 0}
    else:
        cached_stats = result["display_stats"]
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE teams
            SET
                cached_speed = ?,
                cached_stamina = ?,
                cached_power = ?,
                cached_guts = ?,
                cached_wit = ?,
                updated_at = ?
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (
                cached_stats["speed"],
                cached_stats["stamina"],
                cached_stats["power"],
                cached_stats["guts"],
                cached_stats["wit"],
                now,
                int(user_id),
                int(team_slot),
            ),
        )
    return result


def cache_team_stats(user_id):
    results = []
    for team_slot in range(1, 4):
        results.append(cache_uma_stats(user_id, team_slot))
    return results


def get_cached_stats(user_id, team_slot):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT
                cached_speed,
                cached_stamina,
                cached_power,
                cached_guts,
                cached_wit
            FROM teams
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (int(user_id), int(team_slot)),
        ).fetchone()
    if row is None:
        return None
    return {
        "speed": int(row["cached_speed"]),
        "stamina": int(row["cached_stamina"]),
        "power": int(row["cached_power"]),
        "guts": int(row["cached_guts"]),
        "wit": int(row["cached_wit"]),
    }


def get_star_interpolation_details(trainee_data, base_stars):
    base_stats = trainee_data.get("base_stats", [])
    five_star_stats = trainee_data.get("five_star_stats", [])
    if len(base_stats) < 5 or len(five_star_stats) < 5:
        raise ValueError("Incomplete trainee stat data.")
    upgrades_required = 5 - int(base_stars)
    details = {}
    for index, stat_name in enumerate(STAT_NAMES):
        base_value = float(base_stats[index])
        five_star_value = float(five_star_stats[index])
        if upgrades_required <= 0:
            increase_per_star = 0.0
        else:
            increase_per_star = (five_star_value - base_value) / upgrades_required
        details[stat_name] = {
            "base": base_value,
            "five_star": five_star_value,
            "increase_per_star": increase_per_star,
        }
    return details
