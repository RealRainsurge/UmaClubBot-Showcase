from Game.club_state import load_historical_months as _load_club_history


def load_historical_months(club_id=1):
    """Return the synchronized month snapshots belonging to one club."""
    return _load_club_history(int(club_id))


def find_join_dates(history):
    """
    Returns:

    {
        viewer_id: "2026-03",
        ...
    }

    November members are ignored
    because they require manual dates.
    """
    join_dates = {}
    months = sorted(history.keys())
    seen = set()
    for month_key in months:
        data = history[month_key]
        for member in data["members"]:
            viewer_id = str(member["viewer_id"])
            if viewer_id in seen:
                continue
            seen.add(viewer_id)
            if month_key == "2025-11":
                join_dates[viewer_id] = ""
            else:
                join_dates[viewer_id] = month_key
    return join_dates


def calculate_career_fans(history):
    """
    Career fans =
    sum of every monthly gain ever.
    """
    totals = {}
    for data in history.values():
        for member in data["members"]:
            viewer_id = str(member["viewer_id"])
            valid = [x for x in member["daily_fans"] if isinstance(x, int) and x > 0]
            if len(valid) < 2:
                gain = 0
            else:
                gain = valid[-1] - valid[0]
            totals.setdefault(viewer_id, 0)
            totals[viewer_id] += gain
    return totals


def calculate_career_fpd(history):
    """
    FPD =
    career fans / total elapsed active days

    For each monthly history entry, the active
    period begins at the first positive fan value
    and ends at the latest positive fan value.

    Values before the first positive checkpoint
    are ignored.
    """
    career_fans = calculate_career_fans(history)
    active_days = {}
    for data in history.values():
        for member in data["members"]:
            viewer_id = str(member["viewer_id"])
            positive_indexes = [
                index
                for index, value in enumerate(member["daily_fans"])
                if (isinstance(value, int) and value > 0)
            ]
            if len(positive_indexes) < 2:
                days = 0
            else:
                days = positive_indexes[-1] - positive_indexes[0]
            active_days.setdefault(viewer_id, 0)
            active_days[viewer_id] += days
    result = {}
    for viewer_id, fans in career_fans.items():
        days = active_days.get(viewer_id, 0)
        result[viewer_id] = fans / days if days > 0 else 0
    return result
