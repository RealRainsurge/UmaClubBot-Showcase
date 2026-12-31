from datetime import datetime, timezone

from Game.monthly_economy import (
    build_monthly_economy_snapshot,
)

STRIKE_TRACKING_START = "2026-07"


def _usable_club_rank(value):
    """Return a positive provider rank, or ``None`` when it is unavailable."""
    try:
        rank = int(value)
    except (TypeError, ValueError):
        return None
    return rank if rank > 0 else None


def resolve_monthly_club_rank(month, club_history, history_data):
    """Resolve a finalized month rank without replacing valid history with null.

    A historical member snapshot can be complete while uma.moe has not yet
    populated that snapshot's monthly rank.  Retaining a previously recorded
    value lets a delayed report finish, while returning ``None`` safely defers
    a report that truly has no rank to reward against.
    """
    historical = dict(club_history.get(month, {}) or {})
    candidates = [historical.get("rank")]
    circle = dict(history_data.get("circle", {}) or {})
    candidates.extend((circle.get("monthly_rank"), circle.get("rank")))
    for candidate in candidates:
        rank = _usable_club_rank(candidate)
        if rank is not None:
            return rank
    return None


def build_week_discipline_snapshot(
    month,
    week_number,
    weekly_results,
    consecutive_strikes_to_flag=2,
):
    """Build a discipline snapshot from finalized results through one week."""
    month_results = weekly_results.get(month, {})
    week_results = month_results.get(f"week{week_number}", {})
    strike_players = []
    flagged_players = []

    for viewer_id, result in week_results.items():
        if result.get("status") != "STRIKE":
            continue

        viewer_id = str(viewer_id)
        name = result.get("name", "Unknown")
        strike_players.append(
            {
                "viewer_id": viewer_id,
                "name": name,
                "strikes": 1,
            }
        )

        consecutive = 0
        for previous_week in range(week_number, 0, -1):
            week_result = month_results.get(f"week{previous_week}", {}).get(viewer_id)
            if not week_result or week_result.get("status") != "STRIKE":
                break
            consecutive += 1

        if consecutive >= max(1, int(consecutive_strikes_to_flag)):
            flagged_players.append(
                {
                    "viewer_id": viewer_id,
                    "name": name,
                    "consecutive": consecutive,
                }
            )

    return {
        "strike_count": len(strike_players),
        "strike_players": strike_players,
        "flagged_players": flagged_players,
    }


def build_week4_discipline_snapshot(
    month,
    weekly_results,
    consecutive_strikes_to_flag=2,
):
    """Build the month-end discipline recap from finalized Week 4 results."""
    return build_week_discipline_snapshot(
        month,
        4,
        weekly_results,
        consecutive_strikes_to_flag,
    )


def generate_monthly_report(
    month,
    monthly_awards,
    strikes_db,
    members_db,
    monthly_strike_history,
    club_history,
    history_data,
    weekly_results=None,
    week4_strike_threshold=2,
    suppress_discipline=False,
):
    if month not in monthly_awards:
        return None
    # Strike tracking only began in July 2026.
    if suppress_discipline or month < STRIKE_TRACKING_START:
        strike_count = None
        strike_players = []
        flagged_players = []
    else:
        discipline = build_week4_discipline_snapshot(
            month,
            weekly_results or {},
            week4_strike_threshold,
        )
        strike_count = discipline["strike_count"]
        strike_players = discipline["strike_players"]
        flagged_players = discipline["flagged_players"]
    club_rank = resolve_monthly_club_rank(month, club_history, history_data)
    if club_rank is None:
        # Do not create a partial report. Reconciliation will try again once a
        # finalized provider snapshot or preserved rank history is available.
        return None
    report = {
        "month": month,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "awards": monthly_awards[month],
        "strike_count": strike_count,
        "strike_players": strike_players,
        "flagged_players": flagged_players,
        "club_rank": club_rank,
    }
    monthly_economy_members = []
    seen_viewer_ids = set()
    for member in history_data.get("members", []):
        viewer_id = member.get("viewer_id")
        if viewer_id is None or str(viewer_id) in seen_viewer_ids:
            continue
        seen_viewer_ids.add(str(viewer_id))
        monthly_economy_members.append(
            {
                "viewer_id": str(viewer_id),
                "name": (
                    member.get("trainer_name")
                    or member.get("name")
                    or "Unknown"
                ),
            }
        )
    report = build_monthly_economy_snapshot(
        report=report, members=(monthly_economy_members)
    )
    return report
