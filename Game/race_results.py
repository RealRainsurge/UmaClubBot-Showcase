"""Final race-table simulation and Discord-safe formatting."""

import copy
import random
import re

from .race_engine import resolve_turn


SECONDS_PER_TURN = 10.0
METERS_PER_LENGTH = 24.0


def _base_horse_name(display_name):
    name = str(display_name).strip()
    return re.sub(r"\s+\([^()]+\)$", "", name).strip()


def _racer_key(uma):
    return f"{int(uma.team_number)}:{int(uma.team_slot)}"


def _included_racers(state):
    return [
        uma
        for team in state.teams.values()
        for uma in team
        if not getattr(uma, "_results_excluded", False)
    ]


def _automatic_action(uma):
    if uma.finished:
        return {"action_type": "finished"}

    if uma.stamina_remaining <= 0:
        return {"action_type": "recover"}

    return {"action_type": "run"}


def _automatic_actions(team):
    return {
        int(uma.team_slot): _automatic_action(uma)
        for uma in team
    }


def _finish_value(uma):
    return (
        int(uma.finish_turn or 0) - 1
        + float(uma.finish_fraction if uma.finish_fraction is not None else 1.0)
    )


def _finish_time_text(uma):
    total_seconds = max(0.0, _finish_value(uma) * SECONDS_PER_TURN)
    total_tenths = int(round(total_seconds * 10.0))
    minutes, remainder_tenths = divmod(total_tenths, 600)
    seconds = remainder_tenths / 10.0
    return f"{minutes}:{seconds:04.1f}"


def _position_at_finish_time(state, uma, leader):
    turn = int(leader.finish_turn or 0)
    fraction = float(
        leader.finish_fraction if leader.finish_fraction is not None else 1.0
    )
    history = state.position_history.get(turn, {}).get(_racer_key(uma))
    if history is None:
        return float(uma.position)
    start = float(history["start"])
    end = float(history["end"])
    return start + (end - start) * max(0.0, min(1.0, fraction))


def _margin_text(meters):
    meters = max(0.0, float(meters))
    lengths = meters / METERS_PER_LENGTH
    if lengths > 10.0:
        return "DST"
    if lengths < 0.05:
        return "DH"

    labels = [
        (0.05, "NS"),
        (0.10, "SHD"),
        (0.20, "HD"),
        (0.25, "NK"),
        (0.50, "1/2"),
        (0.75, "3/4"),
        (1.00, "1"),
        (1.25, "1 1/4"),
        (1.50, "1 1/2"),
        (1.75, "1 3/4"),
    ]
    for whole in range(2, 11):
        labels.append((float(whole), f"{whole}"))
        if whole < 10:
            labels.append((whole + 0.5, f"{whole} 1/2"))
    return min(labels, key=lambda item: abs(lengths - item[0]))[1]


def _favorite_ranks(racers):
    entries = [
        (
            -sum(float(value) for value in uma.race_stats.values()),
            random.random(),
            _racer_key(uma),
        )
        for uma in racers
    ]
    entries.sort()
    return {
        racer_key: rank
        for rank, (_, _, racer_key) in enumerate(entries, start=1)
    }


def complete_race_results(state):
    """Privately finish every real racer without changing the declared winner."""
    cached = getattr(state, "_race_result_rows", None)
    if cached is not None:
        return list(cached)
    if not state.completed:
        return []

    simulation = copy.deepcopy(state)
    included = _included_racers(simulation)
    simulation.completed = False
    safety_turns = 0
    while any(not uma.finished for uma in included):
        if safety_turns >= 200:
            raise RuntimeError("Private race completion exceeded 200 turns.")
        simulation.completed = False
        resolve_turn(
            simulation,
            _automatic_actions(simulation.teams[1]),
            _automatic_actions(simulation.teams[2]),
        )
        safety_turns += 1

    included.sort(
        key=lambda uma: (
            _finish_value(uma),
            float(
                uma.finish_tiebreaker
                if uma.finish_tiebreaker is not None
                else 0.5
            ),
        )
    )
    favorites = _favorite_ranks(included)
    rows = []
    for index, uma in enumerate(included):
        margin = ""
        if index:
            leader = included[index - 1]
            trailing_position = _position_at_finish_time(
                simulation,
                uma,
                leader,
            )
            margin = _margin_text(
                float(simulation.conditions.distance_meters) - trailing_position
            )
        rows.append(
            {
                "fp": index + 1,
                "horse_name": _base_horse_name(uma.display_name),
                "ft": _finish_time_text(uma),
                "margin": margin,
                "favorite": favorites[_racer_key(uma)],
                "trainer": str(
                    getattr(uma, "_trainer_name", None) or "Tracen Academy"
                ),
            }
        )
    state._race_result_rows = rows
    return list(rows)


def _inline_code(text):
    safe_text = str(text).replace("`", "ˋ")
    return f"`{safe_text}`"


def _result_column_width(rows, key, heading):
    values = [heading]
    values.extend(str(row[key]) for row in rows)
    return max(len(value) for value in values)


def _result_table_widths(rows):
    return {
        "fp": _result_column_width(rows, "fp", "FP"),
        "horse_name": _result_column_width(rows, "horse_name", "Horse Name"),
        "ft": _result_column_width(rows, "ft", "FT"),
        "margin": _result_column_width(rows, "margin", "Mrg."),
        "favorite": _result_column_width(rows, "favorite", "Fav"),
    }


def _result_header_text(widths):
    return "  ".join(
        (
            "FP".ljust(widths["fp"]),
            "Horse Name".ljust(widths["horse_name"]),
            "FT".ljust(widths["ft"]),
            "Mrg.".ljust(widths["margin"]),
            "Fav".ljust(widths["favorite"]),
        )
    ).rstrip()


def _result_row_text(row, widths):
    return "  ".join(
        (
            str(row["fp"]).ljust(widths["fp"]),
            str(row["horse_name"]).ljust(widths["horse_name"]),
            str(row["ft"]).ljust(widths["ft"]),
            str(row["margin"]).ljust(widths["margin"]),
            str(row["favorite"]).ljust(widths["favorite"]),
        )
    ).rstrip()


def format_race_results_header(state):
    rows = complete_race_results(state)
    if not rows:
        return ""

    widths = _result_table_widths(rows)
    return _inline_code(_result_header_text(widths))


def format_race_results(state):
    rows = complete_race_results(state)
    if not rows:
        return ""

    widths = _result_table_widths(rows)
    lines = []

    for row in rows:
        lines.append(_inline_code(_result_row_text(row, widths)))
        lines.append(_inline_code(f"    Trainer: {row['trainer']}"))

    results = "\n".join(lines)

    if any(row["margin"] == "DH" for row in rows[1:]):
        return (
            "📷 Photo-finish review confirmed the displayed order.\n"
            f"{results}"
        )

    return results