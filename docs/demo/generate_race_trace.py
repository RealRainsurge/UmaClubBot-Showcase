"""Offline reproducible synthetic trace: no database, credentials or live Discord bot.
Requires the original UmaClubBot checkout and its Python dependencies.
Example: python generate_race_trace.py --checkout PATH_TO_UMACLUBBOT
"""
import argparse
import json
import random
import sys
from pathlib import Path


def generate():
    from Game.race_engine import (
        RaceConditions, RaceState, RaceUma, resolve_turn, is_push_target_eligible
    )
    cases = {}
    for label, policy in [
        ("Steady pace", "run"), ("Stamina management", "recover"),
        ("Tactical contact", "push"),
    ]:
        random.seed(20261230)
        teams = {}
        profiles = [(930,780,720,840,1000), (830,930,970,700,900),
                    (870,1060,770,850,970)]
        for team in (1, 2):
            teams[team] = []
            for slot, (speed, stamina, power, guts, wit) in enumerate(profiles, 1):
                stats = dict(zip(("speed","stamina","power","guts","wit"),
                                 (speed+(20 if team==2 else 0),stamina,power,guts,wit)))
                teams[team].append(RaceUma(
                    owner_id=team, team_number=team, team_slot=slot,
                    trainee_card_id=990000+team*10+slot,
                    display_name=f"{'Azure' if team==1 else 'Coral'} {slot}",
                    current_stars=3, build_stats=stats.copy(), aptitudes={},
                    mood="normal", mood_modifier=0, race_stats=stats.copy(),
                    support_snapshot=[], stamina_maximum=stamina,
                    stamina_remaining=stamina,
                ))
        state = RaceState(RaceConditions("turf","mile",1600,[],
                                         "Synthetic exhibition","Tokyo"), teams)

        def capture(events, actions):
            return {"turn":state.turn_number-1,
                    "racers":[{"name":u.display_name,"team":u.team_number,
                                "slot":u.team_slot,"distance":round(u.position,1),
                                "stamina":round(u.stamina_remaining,1),
                                "maximum":u.stamina_maximum,
                                "action":actions.get((u.team_number,u.team_slot),"Ready"),
                                "finished":u.finished}
                               for group in state.teams.values() for u in group],
                    "events":[event["message"] for event in events][:14]}

        frames = [capture([], {})]
        for _ in range(100):
            actions, labels = {}, {}
            for team, group in state.teams.items():
                actions[team] = {}
                for uma in group:
                    action = {"action_type":"run"}
                    if (team==1 and not uma.finished and policy=="recover"
                            and uma.stamina_remaining/uma.stamina_maximum<.28):
                        action = {"action_type":"recover"}
                    if team==1 and policy=="push" and uma.team_slot==2 and state.turn_number>1:
                        target = next((v for v in state.teams[2]
                                       if is_push_target_eligible(uma,v,state.turn_number)), None)
                        if target:
                            action = {"action_type":"push","target_team":2,"target_slot":target.team_slot}
                    actions[team][uma.team_slot] = action
                    labels[(team,uma.team_slot)] = action["action_type"].title()
            resolve_turn(state, actions[1], actions[2])
            frames.append(capture(state.event_log, labels))
            if state.completed:
                break
        if not state.completed:
            raise RuntimeError(f"{label} failed to finish in 100 turns.")
        cases[label] = {"frames":frames,"winner":state.winning_uma_name,"turns":len(frames)-1}
    return cases


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=Path(__file__).with_name("race_trace.json"))
    args=parser.parse_args()
    sys.path.insert(0,str(args.checkout.resolve()))
    data=generate()
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    for label,case in data.items():
        print(f"{label}: {case['winner']}, {case['turns']} turns")
