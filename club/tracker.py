from datetime import datetime

from app_core.time_utils import effective_data_datetime


def calculate_monthly_total(daily_fans):
    valid = [x for x in daily_fans if x > 0]
    if len(valid) < 2:
        return 0
    return valid[-1] - valid[0]


def get_new_member_excuse_end_date(current_date):
    year = current_date.year
    month = current_date.month
    day = current_date.day
    #
    # Joined during Week 1.
    # Exempt until Week 2 begins.
    #
    if 1 <= day <= 7:
        return datetime(year, month, 8)
    #
    # Joined during Week 2.
    #
    if 8 <= day <= 14:
        return datetime(year, month, 15)
    #
    # Joined during Week 3.
    #
    if 15 <= day <= 21:
        return datetime(year, month, 22)
    #
    # Joined during Week 4.
    #
    # Their exemption ends when the next
    # month's Week 1 begins.
    #
    if 22 <= day <= 28:
        if month == 12:
            return datetime(year + 1, 1, 1)
        return datetime(year, month + 1, 1)
    #
    # Joined during Days 29–31.
    #
    # There is no quota during these days,
    # so their first actual quota week is
    # next month's Week 1.
    #
    # Therefore they stay excused through
    # that entire first week.
    #
    if month == 12:
        return datetime(year + 1, 1, 1)
    return datetime(year, month + 1, 1)


def apply_first_week_excuse(member_data, current_date, *, reason="joined"):
    excuse_until = get_new_member_excuse_end_date(current_date)
    auto_note = (
        "Automatically excused for first quota week until "
        f"{excuse_until.strftime('%Y-%m-%d')}."
    )
    existing_note = str(member_data.get("officer_notes") or "").strip()
    if existing_note.startswith("Automatically excused for first quota week until "):
        remaining_lines = existing_note.splitlines()[1:]
        existing_note = "\n".join(remaining_lines).strip()
    member_data["excused"] = True
    member_data["new_member_excuse_until"] = excuse_until.strftime("%Y-%m-%d")
    member_data["new_member_auto_excuse"] = True
    member_data["new_member_excuse_reason"] = str(reason)
    member_data["officer_notes"] = (
        f"{auto_note}\n{existing_note}" if existing_note else auto_note
    )


def update_member_database(api_data, members_db, *, join_dates=None):
    """Merge one complete provider roster into a club's member state.

    A club can be connected to Tazuna-bot long after its members joined in
    game.  Historical snapshots therefore need to be available *before* the
    first roster is classified, otherwise every existing member briefly looks
    new and receives a first-week excuse.
    """
    members = api_data.get("members") or []
    join_dates = {
        str(viewer_id): str(join_date or "")
        for viewer_id, join_date in dict(join_dates or {}).items()
    }
    initial_roster = not members_db
    if not members:
        # A real zero-member club is a complete roster too.  Do not alter
        # anything for an empty/failed payload that lacks this confirmation.
        reported_member_count = api_data.get("circle", {}).get("member_count")
        try:
            roster_is_empty = int(reported_member_count) == 0
        except (TypeError, ValueError):
            roster_is_empty = False
        if roster_is_empty:
            for member_data in members_db.values():
                member_data["status"] = "left"
            return (members_db, 0, len(members_db), 0)
        return (members_db, 0, 0, 0)
    club_update = datetime.fromisoformat(
        api_data["circle"]["last_updated"].replace("Z", "+00:00")
    )
    veteran_count = 0
    left_count = 0
    new_count = 0
    current_month = (
        f"{members[0]['year']}-{members[0]['month']:02d}"
    )
    # uma.moe normally returns the current roster only.  Members who have
    # disappeared from that roster used to retain their old ``veteran`` or
    # ``new`` status forever because the loop below never encountered them.
    # That leaked departed members into active quota and removal-review
    # displays.  Only reconcile absences when the response is large enough to
    # represent the provider's reported roster, so a partial response can
    # never mass-mark members as left.
    roster_viewer_ids = {str(member["viewer_id"]) for member in members}
    reported_member_count = api_data.get("circle", {}).get("member_count")
    try:
        roster_is_complete = len(roster_viewer_ids) >= int(reported_member_count)
    except (TypeError, ValueError):
        # Older saved fixtures did not contain member_count.  A non-empty
        # roster remains the best available complete snapshot in that case.
        roster_is_complete = True

    if roster_is_complete:
        for viewer_id, member_data in members_db.items():
            if viewer_id in roster_viewer_ids:
                continue
            if str(member_data.get("status") or "").lower() != "left":
                member_data["status"] = "left"

    for member in members:
        viewer_id = str(member["viewer_id"])
        previous_status = str(
            members_db.get(viewer_id, {}).get("status") or ""
        ).strip().lower()
        member_update = datetime.fromisoformat(
            member["last_updated"].replace("Z", "+00:00")
        )
        stale_hours = (club_update - member_update).total_seconds() / 3600
        is_left = stale_hours >= 24
        join_date = str(
            members_db.get(viewer_id, {}).get("join_date")
            or join_dates.get(viewer_id, "")
        )
        if is_left:
            status = "left"
        elif join_date == current_month:
            status = "new"
        else:
            status = "veteran"
        if viewer_id not in members_db:
            members_db[viewer_id] = {
                "name": member["trainer_name"],
                "join_date": join_date,
                "status": status,
                "excused": False,
                "new_member_excuse_until": None,
                "new_member_auto_excuse": False,
                "new_member_excuse_reason": None,
                "career_fans_produced": 0,
                "career_fpd": 0,
                "processed_weeks": [],
                "awards": {
                    "MVP": 0,
                    "FMVP": 0,
                    "ROM": False,
                    "MIP": 0,
                    "CPOM": 0,
                    "POM": 0,
                },
                "officer_notes": "",
                "viewer_id": member["viewer_id"],
                "last_seen_update": member["last_updated"],
            }
            # Existing members in a newly installed club are a baseline, not
            # fresh joiners. A real current-month arrival still receives the
            # intended automatic exemption when historical data confirms it.
            if not initial_roster and not is_left:
                members_db[viewer_id]["join_date"] = current_month
                members_db[viewer_id]["status"] = "new"
                status = "new"
                apply_first_week_excuse(
                    members_db[viewer_id],
                    effective_data_datetime(),
                    reason="joined",
                )
            elif status == "new" and not is_left:
                apply_first_week_excuse(
                    members_db[viewer_id],
                    effective_data_datetime(),
                    reason="joined",
                )
        elif previous_status == "left" and status != "left":
            apply_first_week_excuse(
                members_db[viewer_id],
                effective_data_datetime(),
                reason="rejoined",
            )
        elif (
            status == "new"
            and previous_status != "new"
            and not is_left
        ):
            # Historical data can arrive after the first roster fetch.  When
            # it then confirms this trainer joined in the current month, grant
            # the normal new-member exemption exactly once.
            apply_first_week_excuse(
                members_db[viewer_id],
                effective_data_datetime(),
                reason="joined",
            )
        members_db[viewer_id]["name"] = member["trainer_name"]
        members_db[viewer_id]["join_date"] = join_date
        members_db[viewer_id]["status"] = status
        members_db[viewer_id]["last_seen_update"] = member["last_updated"]
        if status == "veteran":
            veteran_count += 1
        elif status == "new":
            new_count += 1
        elif status == "left":
            left_count += 1
    # Count the reconciled state rather than only the rows that happened to
    # appear in this response.  A current-roster API omits people who left,
    # so counting only the loop above made a newly detected departure invisible
    # in the sync summary.
    veteran_count = sum(
        1
        for member_data in members_db.values()
        if str(member_data.get("status") or "").lower() == "veteran"
    )
    left_count = sum(
        1
        for member_data in members_db.values()
        if str(member_data.get("status") or "").lower() == "left"
    )
    new_count = sum(
        1
        for member_data in members_db.values()
        if str(member_data.get("status") or "").lower() == "new"
    )
    return (members_db, veteran_count, left_count, new_count)


from club.quota import EXCUSED, determine_status, week_gain


def record_weekly_results(
    api_data,
    weekly_results,
    members_db,
    config,
    completed_weeks,
    *,
    week_policies=None,
    days_in_month=None,
):
    members = api_data.get("members") or []
    if not members:
        return weekly_results
    month_key = (
        f"{members[0]['year']}-{members[0]['month']:02d}"
    )
    if month_key not in weekly_results:
        weekly_results[month_key] = {}
    week_policies = week_policies or {}
    for week in [1, 2, 3, 4, 5]:
        week_key = f"week{week}"
        if week_key not in completed_weeks:
            continue
        # A completed week is an immutable eligibility snapshot. Later roster,
        # excuse, name, or quota changes must never rewrite its outcomes.
        if week_key in weekly_results[month_key]:
            continue
        weekly_results[month_key][week_key] = {}
        for member in members:
            viewer_id = str(member["viewer_id"])
            gain = week_gain(
                member["daily_fans"],
                week,
                days_in_month=days_in_month,
            )
            if gain is None:
                continue
            if members_db[viewer_id]["excused"]:
                status = EXCUSED
            else:
                policy = week_policies.get(week_key)
                pass_quota = (
                    int(policy.pass_quota)
                    if policy is not None
                    else int(config["pass_quota"])
                )
                warning_quota = (
                    int(policy.warning_quota)
                    if policy is not None
                    else int(config["warning_quota"])
                )
                status = determine_status(gain, pass_quota, warning_quota)
            weekly_results[month_key][week_key][viewer_id] = {
                "name": member["trainer_name"],
                "fans": gain,
                "status": status,
            }
    return weekly_results
