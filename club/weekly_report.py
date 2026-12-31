from datetime import datetime, timezone

from club.monthly_report import build_week_discipline_snapshot


def day_has_data(history_data, day_index):
    for member in history_data["members"]:
        if member["daily_fans"][day_index] != 0:
            return True
    return False


def week_has_full_data(history_data, start_day, end_day):
    for day in range(start_day, end_day + 1):
        if not day_has_data(history_data, day):
            return False
    return True


def generate_weekly_report(
    month,
    week_key,
    weekly_results,
    strikes_db,
    members_db,
    api_data,
    club_history,
    pass_quota=None,
    policy=None,
):
    if month not in weekly_results or week_key not in weekly_results[month]:
        return None
    week_data = weekly_results[month][week_key]
    if policy is not None:
        pass_quota = int(policy.pass_quota)
        warning_quota = int(policy.warning_quota)
        strike_threshold = int(policy.consecutive_strikes_to_flag)
        overtime_rank_threshold = policy.overtime_rank_threshold
        coverage_surcharge = int(policy.coverage_surcharge)
    else:
        pass_quota = int(pass_quota or 0)
        warning_quota = pass_quota
        strike_threshold = 2
        overtime_rank_threshold = None
        coverage_surcharge = 0
    passes = 0
    warnings = 0
    strikes = 0
    warning_players = []
    strike_players = []
    top_players = []
    economy_members = []
    for viewer_id, result in week_data.items():
        fans = int(result.get("fans", 0))
        top_players.append(
            {"viewer_id": str(viewer_id), "name": result["name"], "fans": fans}
        )
        status = result["status"]
        if status == "PASS":
            passes += 1
        elif status == "WARNING":
            warnings += 1
            warning_players.append(
                {"viewer_id": str(viewer_id), "name": result["name"]}
            )
        elif status == "STRIKE":
            strikes += 1
            strike_players.append({"viewer_id": str(viewer_id), "name": result["name"]})
        #
        # Weekly economy snapshot
        #
        if pass_quota > 0:
            quota_percentage = fans / pass_quota * 100
        else:
            quota_percentage = 0.0
        economy_members.append(
            {
                "viewer_id": str(viewer_id),
                "name": result["name"],
                "weekly_gain": fans,
                "quota_percentage": quota_percentage,
                "excused": status == "EXCUSED",
            }
        )
    top_players = sorted(top_players, key=lambda x: x["fans"], reverse=True)[:3]
    rank = club_history.get(month, {}).get("rank")
    overtime = (
        rank is not None
        and overtime_rank_threshold is not None
        and int(rank) > int(overtime_rank_threshold)
    )
    overtime_reason = (
        f"Club rank below Top {int(overtime_rank_threshold):,}"
        if overtime
        else None
    )
    week_number = int(week_key.removeprefix("week"))
    discipline = build_week_discipline_snapshot(
        month,
        week_number,
        weekly_results,
        strike_threshold,
    )
    flagged_players = discipline["flagged_players"]
    return {
        "month": month,
        "week": week_key,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "pass_quota_snapshot": int(pass_quota),
        "warning_quota_snapshot": int(warning_quota),
        "coverage_surcharge_snapshot": coverage_surcharge,
        "consecutive_strikes_to_flag_snapshot": strike_threshold,
        "overtime_rank_threshold_snapshot": overtime_rank_threshold,
        "economy_members": economy_members,
        "club_rank": rank,
        "passes": passes,
        "warnings": warnings,
        "strikes": strikes,
        "warning_players": warning_players,
        "strike_players": strike_players,
        "flagged_players": flagged_players,
        "top_3": top_players,
        "overtime": overtime,
        "overtime_reason": overtime_reason,
    }
