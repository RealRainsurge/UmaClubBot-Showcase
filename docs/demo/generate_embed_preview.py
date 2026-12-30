"""Generate actual Discord embed and component payloads offline, without login.

Uses the same seeded tactical-contact race as the included trace at Turn 9.
The synthetic trainer names are the only mocked account dependency.
"""
import asyncio
import json
from pathlib import Path
import random
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from Game.race_engine import RaceConditions, RaceState, RaceUma, resolve_turn, is_push_target_eligible
from Game import race_views


def state_at_turn_nine():
    random.seed(20261230)
    teams = {}
    profiles = [(930,780,720,840,1000), (830,930,970,700,900), (870,1060,770,850,970)]
    for team in (1,2):
        teams[team] = []
        for slot,(speed,stamina,power,guts,wit) in enumerate(profiles,1):
            scores = dict(zip(("speed","stamina","power","guts","wit"),
                              (speed+(20 if team==2 else 0),stamina,power,guts,wit)))
            teams[team].append(RaceUma(
                owner_id=team, team_number=team, team_slot=slot,
                trainee_card_id=990000+team*10+slot, display_name=f"{'Azure' if team==1 else 'Coral'} {slot}",
                current_stars=3, build_stats=scores.copy(), aptitudes={}, mood="normal",
                mood_modifier=0, race_stats=scores.copy(), support_snapshot=[],
                stamina_maximum=stamina, stamina_remaining=stamina,
            ))
    state=RaceState(RaceConditions("turf","mile",1600,[],"Synthetic exhibition","Tokyo"),teams)
    for _ in range(8):
        actions={team:{} for team in teams}
        for team,racers in teams.items():
            for uma in racers:
                action={"action_type":"run"}
                if team==1 and uma.team_slot==2 and state.turn_number>1:
                    target=next((v for v in teams[2] if is_push_target_eligible(uma,v,state.turn_number)),None)
                    if target:
                        action={"action_type":"push","target_team":2,"target_slot":target.team_slot}
                actions[team][uma.team_slot]=action
        resolve_turn(state, actions[1], actions[2])
    expected=json.loads(Path(__file__).with_name("race_trace.json").read_text(encoding="utf-8"))["Tactical contact"]["frames"][8]
    actual=[(uma.display_name,round(uma.position,1),round(uma.stamina_remaining,1)) for group in teams.values() for uma in group]
    assert actual==[(r["name"],r["distance"],r["stamina"]) for r in expected["racers"]]
    return state,expected


def omit_ephemeral_ids(value):
    # Discord assigns random custom IDs to buttons; they are not meaningful
    # in a standalone demonstration and would undermine reproducibility.
    if isinstance(value, list):
        return [omit_ephemeral_ids(item) for item in value]
    if isinstance(value, dict):
        return {key: omit_ephemeral_ids(item) for key, item in value.items() if key != "custom_id"}
    return value


async def generate():
    state,frame=state_at_turn_nine()
    one=SimpleNamespace(id=1,display_name="Trainer Azure")
    two=SimpleNamespace(id=2,display_name="Trainer Coral")
    with patch.object(race_views,"get_club_trainer_name",side_effect=lambda user_id,fallback:fallback):
        session=race_views.DiscordRaceSession(bot=None,race_id=1,state=state,player_one=one,player_two=two,
                                              wager=0,public_channel=None)
    session.turn_drafts[1]=session.build_default_actions(1)
    panel=race_views.RaceActionPanel(session,owner_id=1,team_number=1,turn_number=state.turn_number)
    return {
        "public_embed":session.build_public_embed().to_dict(),
        "public_components":omit_ephemeral_ids(session.public_view.to_components()),
        "private_embed":session.build_action_embed(1).to_dict(),
        "private_components":omit_ephemeral_ids(panel.to_components()),
        "frame":frame,
        "synthetic":True,
    }


if __name__=="__main__":
    data=asyncio.run(generate())
    output=Path(__file__).with_name("embed_preview.json")
    output.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Generated public race embed, private action embed and actual Discord view components at Turn 9.")
