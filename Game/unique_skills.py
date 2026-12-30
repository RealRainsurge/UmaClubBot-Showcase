"""Generic unique-skill framework for future Raid Bosses and held items.

This module intentionally does not define a Raid mode. It provides the common
registry, activation checks, hook dispatch, and presentation payloads that a
Raid implementation can reuse later.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

PassiveHandler = Callable[[str, Any, Any, Dict[str, Any]], None]
CanActivateHandler = Callable[[Any, Any, Dict[str, Any]], bool]
ActiveHandler = Callable[[Any, Any, Dict[str, Any]], Dict[str, Any]]


@dataclass(frozen=True)
class UniqueSkillDefinition:
    skill_id: str
    name: str
    description: str = ""
    active: bool = False
    one_time_use: bool = True
    npc_bypasses_wit_check: bool = True
    presentation_title: Optional[str] = None
    presentation_text: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    passive_handler: Optional[PassiveHandler] = None
    can_activate_handler: Optional[CanActivateHandler] = None
    active_handler: Optional[ActiveHandler] = None


_SKILL_REGISTRY: Dict[str, UniqueSkillDefinition] = {}


def register_unique_skill(definition: UniqueSkillDefinition):
    skill_id = str(definition.skill_id).strip()
    if not skill_id:
        raise ValueError("Unique skills require a non-empty skill_id.")
    _SKILL_REGISTRY[skill_id] = definition
    return definition


def get_unique_skill(skill_id):
    if skill_id is None:
        return None
    return _SKILL_REGISTRY.get(str(skill_id).strip())


def get_uma_unique_skill_ids(uma):
    """Return every distinct boss/held unique carried by an in-race Uma.

    Existing saved sessions only contain the singular held-skill attribute.
    It remains a fallback while new states carry the plural item list.
    """
    raw_ids = [getattr(uma, "_boss_unique_skill_id", None)]
    raw_ids.extend(getattr(uma, "_held_unique_skill_ids", ()) or ())
    raw_ids.append(getattr(uma, "_held_unique_skill_id", None))
    seen = set()
    result = []
    for raw_id in raw_ids:
        skill_id = str(raw_id or "").strip()
        if skill_id and skill_id not in seen and get_unique_skill(skill_id):
            seen.add(skill_id)
            result.append(skill_id)
    return tuple(result)


def get_uma_unique_skills(uma):
    return tuple(
        definition
        for skill_id in get_uma_unique_skill_ids(uma)
        if (definition := get_unique_skill(skill_id)) is not None
    )


def set_held_unique_skill_ids(uma, skill_ids):
    """Attach held-item skills while retaining the legacy singular field."""
    normalized = []
    for raw_id in skill_ids or ():
        skill_id = str(raw_id or "").strip()
        if skill_id and skill_id not in normalized:
            normalized.append(skill_id)
    uma._held_unique_skill_ids = tuple(normalized)
    uma._held_unique_skill_id = normalized[0] if normalized else None
    return uma._held_unique_skill_ids


def list_unique_skills():
    return list(_SKILL_REGISTRY.values())


def run_passive_hook(skill_id, hook_name, state, uma, context=None):
    definition = get_unique_skill(skill_id)
    if definition is None or definition.passive_handler is None:
        return
    definition.passive_handler(
        str(hook_name),
        state,
        uma,
        dict(context or {}),
    )


def can_activate_unique_skill(skill_id, state, uma, context=None):
    definition = get_unique_skill(skill_id)
    if definition is None or not definition.active:
        return False
    if definition.can_activate_handler is None:
        return True
    return bool(
        definition.can_activate_handler(
            state,
            uma,
            dict(context or {}),
        )
    )


def activate_unique_skill(skill_id, state, uma, context=None):
    definition = get_unique_skill(skill_id)
    if definition is None:
        raise ValueError("Unknown unique skill.")
    if not definition.active:
        raise ValueError("That unique skill is passive and cannot be selected.")
    if not can_activate_unique_skill(skill_id, state, uma, context):
        raise ValueError("That unique skill cannot be activated right now.")
    if definition.active_handler is None:
        raise ValueError("That unique skill does not have an active handler yet.")
    return definition.active_handler(
        state,
        uma,
        dict(context or {}),
    )


def build_unique_skill_presentation(skill_id, user_display_name=None):
    """Return a Discord-agnostic payload for a dramatic activation message."""
    definition = get_unique_skill(skill_id)
    if definition is None:
        return None
    title = definition.presentation_title or f"✨ {definition.name}"
    text = definition.presentation_text or (
        f"{user_display_name + ' activated ' if user_display_name else ''}"
        f"**{definition.name}**!"
    )
    presentation = {
        "title": title,
        "description": text,
        "skill_name": definition.name,
    }
    presentation_color = definition.metadata.get("presentation_color")
    if presentation_color is not None:
        presentation["color"] = int(presentation_color)
    return presentation


def _bullet_shot_condition(state, uma, context):
    distance = float(state.conditions.distance_meters)
    remaining = max(0.0, distance - float(uma.position))
    racers = [r for team in state.teams.values() for r in team if not r.finished]
    first = max((r.position for r in racers), default=uma.position)
    return remaining <= distance * 0.25 and float(uma.position) < first


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="bullet_shot",
        name="Bullet Shot!",
        description="Dicta Striker's full-power finishing burst.",
        active=True,
        one_time_use=False,
        npc_bypasses_wit_check=True,
        presentation_title="💥 BULLET SHOT!",
        presentation_text='**Dicta Striker:** “Now—Bullet Shot! Try and keep up!”',
        can_activate_handler=_bullet_shot_condition,
        metadata={
            "stat_multiplier": 1.4,
            "stamina_multiplier": 2.0,
            "late_start": "massive",
            "turn1_rushed": "increased",
        },
    )
)


def _a_perfect_victory_condition(state, uma, context):
    race_distance = float(state.conditions.distance_meters)
    if float(uma.position) < race_distance * 0.55:
        return False
    active_racers = [
        racer
        for team in state.teams.values()
        for racer in team
        if not racer.finished and not getattr(racer, "_results_excluded", False)
    ]
    leader = max(
        (float(racer.position) for racer in active_racers),
        default=float(uma.position),
    )
    return leader - float(uma.position) <= 400.0


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="a_perfect_victory",
        name="A Perfect Victory!",
        description="Tokino Minoru's flawless third-corner acceleration.",
        active=False,
        one_time_use=True,
        npc_bypasses_wit_check=True,
        presentation_title="⏱️ A PERFECT VICTORY!",
        metadata={
            "a_perfect_victory": True,
            "presentation_color": 3066993,
            "activation_race_fraction": 0.55,
            "activation_range": 400.0,
            "run_movement_bonuses": (0.15, 0.20, 0.25, 0.30),
            "run_stamina_reduction": 0.40,
            "power_guts_bonus": 0.25,
            "behind_bonus": 0.10,
            "activation_line": (
                "Faster... further... If this dream has a finish, "
                "I will reach it with a perfect victory!"
            ),
        },
        can_activate_handler=_a_perfect_victory_condition,
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="a_perfect_victory_player",
        name="A Perfect Victory!",
        description="A weakened inheritable form of Tokino Minoru's unique.",
        active=False,
        one_time_use=True,
        npc_bypasses_wit_check=False,
        presentation_title="⏱️ A Perfect Victory!",
        metadata={
            "a_perfect_victory": True,
            "presentation_color": 3066993,
            "activation_race_fraction": 0.55,
            "activation_range": 400.0,
            "durations": 3,
            "run_movement_bonuses": (0.10, 0.15, 0.20),
            "run_stamina_reduction": 0.20,
            "guts_bonus": 0.15,
            "activation_line": (
                "I can see it—the perfect path through this race."
            ),
        },
        can_activate_handler=_a_perfect_victory_condition,
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="tremendous_machine",
        name="Tremendous Machine",
        description=(
            "Secretariat's boss-only Run replacement with progressive Power."
        ),
        active=True,
        one_time_use=False,
        npc_bypasses_wit_check=True,
        presentation_title="⚙️ TREMENDOUS MACHINE",
        presentation_text=(
            '**Secretariat:** “There it is—the pace only I can hear. '
            'From here on, I’m racing the clock.”'
        ),
        metadata={
            "run_replacement": True,
            "presentation_color": 3447003,
            "progressive_power_per_percent": 0.01,
            "automatic_duel_win": True,
            "automatic_push_defense": "overwhelming",
        },
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="tremendous_machine_player",
        name="Tremendous Machine",
        description="A weakened inheritable form of Secretariat's unique.",
        active=True,
        one_time_use=False,
        npc_bypasses_wit_check=False,
        presentation_title="⚙️ Tremendous Machine",
        metadata={
            "run_replacement": True,
            "presentation_color": 3447003,
            "progressive_power_per_percent": 0.005,
            "duel_chance_bonus": 0.50,
            "automatic_push_defense": "dominant",
        },
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="the_rest_nowhere",
        name="The Rest Nowhere",
        description="Eclipse's boss-only endurance and separation passive.",
        active=False,
        one_time_use=False,
        presentation_title="🛣️ THE REST NOWHERE",
        metadata={
            "rest_nowhere": True,
            "presentation_color": 15844367,
            "activation_race_fraction": 0.50,
            "mark_distance": 220.0,
            "marked_speed_multiplier": 0.95,
            "marked_stamina_cost_multiplier": 1.05,
            "bonus_per_mark": 0.05,
            "maximum_bonus": 0.20,
            "early_power_fraction": 0.40,
            "early_power_use_limit": 2,
            "activation_line": (
                "First is the only place with a name. "
                "Everything behind it is nowhere."
            ),
        },
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="the_rest_nowhere_player",
        name="The Rest Nowhere",
        description="A weakened inheritable form of Eclipse's passive.",
        active=False,
        one_time_use=False,
        npc_bypasses_wit_check=False,
        presentation_title="🛣️ The Rest Nowhere",
        metadata={
            "rest_nowhere": True,
            "presentation_color": 15844367,
            "activation_race_fraction": 0.50,
            "mark_distance": 220.0,
            "bonus_per_mark": 0.05,
            "maximum_bonus": 0.20,
            "early_power_fraction": 0.20,
            "early_power_use_limit": 2,
            "activation_line": "Everything behind this stride fades into nowhere.",
        },
    )
)


_OBEY_PLAYER_METADATA = {
    "obey_passive": True,
    "activation_race_fraction": 0.50,
    "activation_line": (
        "The entire race has narrowed to one winning path. "
        "I'm putting everything on it."
    ),
    "durations": {1: 1, 2: 2, 3: 3, 4: 4},
    "wit_speed_percent": {1: 0.05, 2: 0.10, 3: 0.20, 4: 0.40},
    "run_stamina_reduction": {1: 0.05, 2: 0.10, 3: 0.20, 4: 0.40},
    "wit_failure_reduction": {1: 0.20, 2: 0.40, 3: 0.60, 4: 0.80},
    "enemy_wit_failure_increase": {1: 0.05, 2: 0.10, 3: 0.15, 4: 0.20},
}


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="all_in_on_japans_stage_player",
        name="All In on Japan's Stage",
        description=(
            "Obey Your Master's tiered strategic passive. The holder wagers "
            "everything on one successfully read opening per race."
        ),
        active=False,
        one_time_use=True,
        npc_bypasses_wit_check=False,
        presentation_title="🎭 All In on Japan's Stage",
        metadata=_OBEY_PLAYER_METADATA,
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="all_in_on_japans_stage",
        name="All In on Japan's Stage",
        description=(
            "Obey Your Master's boss-only Tier 5 form of her strategic passive."
        ),
        active=False,
        one_time_use=True,
        npc_bypasses_wit_check=True,
        presentation_title="🎭 ALL IN ON JAPAN'S STAGE",
        metadata={
            **_OBEY_PLAYER_METADATA,
            "boss_tier": 5,
            "activation_line": (
                "No more masks. I've wagered everything on this race."
            ),
            "durations": {**_OBEY_PLAYER_METADATA["durations"], 5: 5},
            "wit_speed_percent": {
                **_OBEY_PLAYER_METADATA["wit_speed_percent"],
                5: 0.50,
            },
            "run_stamina_reduction": {
                **_OBEY_PLAYER_METADATA["run_stamina_reduction"],
                5: 0.50,
            },
            "wit_failure_reduction": {
                **_OBEY_PLAYER_METADATA["wit_failure_reduction"],
                5: 1.00,
            },
            "enemy_wit_failure_increase": {
                **_OBEY_PLAYER_METADATA["enemy_wit_failure_increase"],
                5: 0.25,
            },
        },
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="bullet_shot_player",
        name="Bullet Shot!",
        description="A weakened inheritable version of Dicta Striker's unique skill.",
        active=True,
        one_time_use=False,
        npc_bypasses_wit_check=False,
        presentation_title="💥 BULLET SHOT!",
        presentation_text="A borrowed legend erupts—**Bullet Shot!**",
        can_activate_handler=_bullet_shot_condition,
        metadata={
            "stat_multiplier": 1.2,
            "stamina_multiplier": 1.5,
            "late_start": "sizable",
            "turn1_rushed": "slight",
        },
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="little_miss_monster",
        name="Little Miss ♪ Monster ☆",
        description=(
            "Haiseiko's passive unique skill. It expands her Duel window and "
            "draws Power and Guts from every nearby rival and teammate."
        ),
        active=False,
        one_time_use=False,
        presentation_title="🎤 Little Miss ♪ Monster ☆",
        metadata={
            "duel_passive": True,
            "duel_range_meters": 200.0,
            "duel_start_race_fraction": 0.65,
            "nearby_stat_bonus": 0.40,
            "activation_line": (
                "Hear that? The louder they cheer, the stronger this little "
                "monster gets! ☆"
            ),
        },
    )
)


register_unique_skill(
    UniqueSkillDefinition(
        skill_id="little_miss_monster_player",
        name="Little Miss ♪ Monster ☆",
        description=(
            "A weakened inheritable form of Haiseiko's passive unique skill."
        ),
        active=False,
        one_time_use=False,
        npc_bypasses_wit_check=False,
        presentation_title="🎤 Little Miss ♪ Monster ☆",
        metadata={
            "duel_passive": True,
            "duel_range_meters": 150.0,
            "duel_start_race_fraction": 0.70,
            "nearby_stat_bonus": 0.20,
            "activation_line": (
                "The crowd's excitement surges through every stride!"
            ),
        },
    )
)
