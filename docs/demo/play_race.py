"""Play a fictional exhibition using the real UmaClubBot race engine.

No Discord connection, credentials, database or external services are used.
Run from the repository root: python docs/demo/play_race.py
"""
import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from Game.game_config import (
    MAX_STAT, MIN_RACE_DISTANCE, MAX_RACE_DISTANCE, RACE_DISTANCE_STEP,
    RACE_DISTANCE_WEIGHTS, STAT_NAMES,
)
from Game.race_engine import (
    RaceConditions, RaceState, RaceUma, get_distance_category,
    is_push_target_eligible, resolve_turn, validate_team_actions,
)


PROFILES = [(930, 780, 720, 840, 1000), (830, 930, 970, 700, 900), (870, 1060, 770, 850, 970)]
MAX_TURNS = 300


def default_profiles():
    return list(PROFILES) + [(row[0] + 20, *row[1:]) for row in PROFILES]


def random_profiles(rng):
    """Fictional, reasonably developed player builds within the real stat cap."""
    return [tuple(rng.randint(500, MAX_STAT) for _ in STAT_NAMES) for _ in range(6)]


def parse_stats(text):
    """Accept five integers in Speed/Stamina/Power/Guts/Wit order."""
    try:
        values = tuple(int(n) for n in text.replace(",", " ").split())
    except (AttributeError, ValueError):
        raise ValueError("Enter five whole numbers (Speed Stamina Power Guts Wit).") from None
    return validate_profile(values)


def validate_profile(values):
    if len(values) != len(STAT_NAMES) or any(
        type(n) is not int or not 1 <= n <= MAX_STAT for n in values
    ):
        raise ValueError(f"Enter five whole numbers from 1 to {MAX_STAT}.")
    return tuple(values)


def make_race(seed, profiles=None, surface="turf", distance=1600):
    """Construct a synthetic exhibition from final race-stat values.

    Every fictional racer has neutral mood and aptitudes, no support cards,
    inherited skills, held items or bonus-stat thresholds. Those systems are not
    simulated by the exhibition setup; turns use the real race engine.
    """
    if surface not in RACE_DISTANCE_WEIGHTS:
        raise ValueError("Choose turf or dirt.")
    if (type(distance) is not int or not MIN_RACE_DISTANCE <= distance <= MAX_RACE_DISTANCE
            or distance % RACE_DISTANCE_STEP):
        raise ValueError(f"Choose a distance from {MIN_RACE_DISTANCE} to {MAX_RACE_DISTANCE} "
                         f"metres in steps of {RACE_DISTANCE_STEP}.")
    profiles = default_profiles() if profiles is None else list(profiles)
    if len(profiles) != 6:
        raise ValueError("Six profiles are required: Azure 1-3 followed by Coral 1-3.")
    profiles = [validate_profile(row) for row in profiles]
    random.seed(seed)
    teams = {}
    for team in (1, 2):
        teams[team] = []
        for slot in range(1, 4):
            stats = dict(zip(STAT_NAMES, profiles[(team - 1) * 3 + slot - 1]))
            stamina = stats["stamina"]
            teams[team].append(RaceUma(
                owner_id=team, team_number=team, team_slot=slot,
                trainee_card_id=990000 + team * 10 + slot,
                display_name=f"{'Azure' if team == 1 else 'Coral'} {slot}",
                current_stars=3, build_stats=stats.copy(), aptitudes={},
                mood="normal", mood_modifier=0, race_stats=stats.copy(),
                support_snapshot=[], stamina_maximum=stamina, stamina_remaining=stamina,
            ))
    return RaceState(RaceConditions(surface, get_distance_category(distance), distance, [],
                                    "Fictional exhibition", "Tokyo"), teams)


def show_profiles(state):
    print(f"{'Racer':<12}" + "".join(f"{name.title():>10}" for name in STAT_NAMES))
    for team in state.teams.values():
        for racer in team:
            print(f"{racer.display_name:<12}" + "".join(
                f"{racer.build_stats[name]:>10}" for name in STAT_NAMES))


def display(state):
    c = state.conditions
    print(f"\nTurn {state.turn_number} | {c.venue}, {c.distance_meters:,} m {c.surface} ({c.distance_category})")
    print(f"{'Racer':<12} {'Progress':<27} {'Distance':>10} {'Stamina':>10}")
    for team in state.teams.values():
        for racer in team:
            filled = max(0, min(24, int(24 * racer.position / c.distance_meters)))
            bar = "#" * filled + "-" * (24 - filled)
            stamina = 100 * racer.stamina_remaining / racer.stamina_maximum
            print(f"{racer.display_name:<12} |{bar}| {racer.position:8.1f}m {stamina:8.1f}%")
    print()


def available_actions(state, racer, pushed=False):
    options = {"r": {"action_type": "run"}, "s": {"action_type": "recover"}}
    if racer.finished:
        return {"r": {"action_type": "run"}}
    if not pushed:
        for enemy in state.teams[2]:
            if is_push_target_eligible(racer, enemy, state.turn_number):
                options[f"p{enemy.team_slot}"] = {
                    "action_type": "push", "target_team": 2, "target_slot": enemy.team_slot
                }
    return options


def choose_actions(state, automatic=False):
    actions = {}
    pushed = False
    for racer in state.teams[1]:
        if racer.finished:
            actions[racer.team_slot] = {"action_type": "run"}
            continue
        options = available_actions(state, racer, pushed)
        if automatic:
            key = "s" if racer.stamina_remaining < 0.25 * racer.stamina_maximum else "r"
            eligible = [action for action in options if action.startswith("p")]
            if racer.team_slot == 2 and eligible:
                key = eligible[0]
        else:
            choices = "r = Run, s = Recover"
            for key in options:
                if key.startswith("p"):
                    enemy = state.teams[2][int(key[1:]) - 1]
                    choices += f", {key} = Push {enemy.display_name}"
            while True:
                key = input(f"{racer.display_name} ({choices}) [r]: ").strip().lower() or "r"
                if key in options:
                    break
                print("Choose one of the listed actions.")
        actions[racer.team_slot] = options[key]
        pushed = pushed or key.startswith("p")
    validate_team_actions(state, 1, actions)
    return actions


def opponent_actions(state):
    return {r.team_slot: {"action_type": "recover" if (
        not r.finished and r.stamina_remaining < 0.20 * r.stamina_maximum
    ) else "run"} for r in state.teams[2]}


def prompt_choice(prompt, choices, default):
    while True:
        value = input(f"{prompt} [{default}]: ").strip().lower() or default
        if value in choices:
            return value
        print("Choices:", ", ".join(choices))


def setup_profiles(rng, defaults=None):
    profiles = list(defaults or default_profiles())
    print(f"Enter Speed Stamina Power Guts Wit (1-{MAX_STAT}), separated by spaces.")
    print("Press Enter to keep a racer's defaults, or type random to randomize that racer.")
    for index, profile in enumerate(profiles):
        name = f"{'Azure' if index < 3 else 'Coral'} {index % 3 + 1}"
        while True:
            raw = input(f"{name} [{' '.join(map(str, profile))}]: ").strip()
            if not raw:
                break
            try:
                profiles[index] = (tuple(rng.randint(500, MAX_STAT) for _ in STAT_NAMES)
                                   if raw.lower() == "random" else parse_stats(raw))
                break
            except ValueError as exc:
                print(exc)
    return profiles


def parse_distance(distance):
    try:
        value = int(distance)
    except (ValueError, TypeError):
        raise ValueError("Distance must be a whole number.") from None
    if not MIN_RACE_DISTANCE <= value <= MAX_RACE_DISTANCE or value % RACE_DISTANCE_STEP:
        raise ValueError(f"Distance must be {MIN_RACE_DISTANCE}-{MAX_RACE_DISTANCE} m "
                         f"in steps of {RACE_DISTANCE_STEP}.")
    return value


def resolve_setup(args, rng, interactive):
    profiles = None
    if args.stats:
        if len(args.stats) != 6:
            raise ValueError("--stats must be specified six times (Azure 1-3, Coral 1-3).")
        profiles = [parse_stats(row) for row in args.stats]
    elif args.randomize:
        profiles = random_profiles(rng)
    elif interactive:
        mode = prompt_choice("Racer setup: default / manual / random",
                             ("default", "manual", "random"), "default")
        if mode == "manual":
            profiles = setup_profiles(rng)
        elif mode == "random":
            profiles = random_profiles(rng)
    surface = args.surface
    if surface is None:
        surface = prompt_choice("Surface: turf / dirt", ("turf", "dirt"), "turf") if interactive else "turf"
    distance = args.distance
    if interactive and distance is None:
        while True:
            raw = input("Distance in metres (1000-3600, steps of 100; or random) [1600]: ").strip().lower()
            try:
                distance = (rng.choices(list(RACE_DISTANCE_WEIGHTS[surface]),
                                        list(RACE_DISTANCE_WEIGHTS[surface].values()), k=1)[0]
                            if raw == "random" else parse_distance(raw or "1600"))
                break
            except ValueError as exc:
                print(exc)
    return profiles, surface, 1600 if distance is None else parse_distance(distance)


def main():
    # Some Windows terminals cannot display every Unicode event.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261230,
                        help="change the reproducible race/random-build seed")
    parser.add_argument("--auto", action="store_true", help="play automatically instead of prompting")
    parser.add_argument("--setup", action="store_true", help="prompt for setup even with redirected input")
    parser.add_argument("--surface", choices=tuple(RACE_DISTANCE_WEIGHTS))
    parser.add_argument("--distance", type=int, metavar="METRES")
    profile_group = parser.add_mutually_exclusive_group()
    profile_group.add_argument("--randomize", action="store_true", help="randomize all six racers' stats")
    profile_group.add_argument("--stats", action="append", metavar='"SPD STA POW GUT WIT"',
                               help="provide one racer; repeat six times in Azure 1-3, Coral 1-3 order")
    args = parser.parse_args()
    print("UmaClubBot offline exhibition: you control Team Azure. Team Coral runs against you.")
    print("Run advances distance; Recover restores energy; Push is offered when an opponent is in range.")
    print("The real race engine resolves each turn. Fictional racers start with neutral mood and aptitudes.")
    try:
        rng = random.Random(args.seed)
        profiles, surface, distance = resolve_setup(args, rng, args.setup or (not args.auto and sys.stdin.isatty()))
        state = make_race(args.seed, profiles, surface, distance)
        show_profiles(state)
        for _ in range(MAX_TURNS):
            display(state)
            actions = choose_actions(state, args.auto)
            resolve_turn(state, actions, opponent_actions(state))
            for event in state.event_log:
                print("  " + event["message"])
            if state.completed:
                display(state)
                print(f"Winner: {state.winning_uma_name}")
                return
        print(f"Demo ended after {MAX_TURNS} turns with no winner. Try stronger racers or a shorter race.")
    except (EOFError, KeyboardInterrupt):
        print("\nDemo ended; nothing has been saved.")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
