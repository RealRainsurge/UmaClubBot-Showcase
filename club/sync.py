import asyncio
import calendar
import copy
from pathlib import Path
from datetime import date, datetime, timedelta

from club.api import get_circle_data, get_circle_snapshot
from club.awards import calculate_awards
from Game.club_state import (
    apply_monthly_award_counters,
    delete_unposted_report,
    load_future_excuses,
    load_members,
    load_monthly_awards,
    load_monthly_discipline,
    load_onboarding_state,
    load_rank_history,
    load_monthly_reports,
    load_strikes,
    load_weekly_results,
    load_weekly_reports,
    save_future_excuses,
    save_members,
    save_monthly_awards,
    save_monthly_discipline,
    save_rank_history,
    save_report,
    save_strikes,
    save_weekly_results,
    snapshot_is_finalized,
    touch_historical_backfill,
)
from Game.club_verification import detect_leader_change
from Game.club_context import get_club_context_by_club_id
from Game.club_admin import suspend_provider_archived_club
from Game.monthly_economy import process_monthly_report_economy
from Game.club_policies import (
    load_week_policy_snapshots,
    resolve_week_policy,
)
from Game.legacy_club_import import require_legacy_state_imported
from club.history import (
    calculate_career_fans,
    calculate_career_fpd,
    find_join_dates,
    load_historical_months,
)
from club.monthly_report import build_week4_discipline_snapshot, generate_monthly_report
from app_core.project_config import require_project_config
from club.strike_engine import process_strikes
from app_core.time_utils import (
    CLUB_TIMEZONE,
    DATA_DAY_ROLLOVER_HOUR,
    effective_data_date,
)
from club.tracker import record_weekly_results, update_member_database
from club.weekly_report import generate_weekly_report
from club.historical_import import get_history_months, month_key


def _apply_monthly_award_counters(club_id, month, awards, members_db):
    """Apply permanent profile award counters exactly once per club-month."""
    return apply_monthly_award_counters(club_id, month, awards, members_db)


def apply_historical_onboarding_backfill(
    *,
    club_id,
    historical_months,
    members_db,
    monthly_awards,
    monthly_reports,
    club_history,
):
    """Backfill monthly awards/rewards for a new installation exactly once.

    Weekly quota results are intentionally not reconstructed: the historical
    snapshots cannot safely establish old excuses, warnings, strikes, or
    removal reviews. Backfilled monthly records are retained for auditability
    but suppressed from Discord delivery, so a new club is not flooded with
    months of old reports.
    """
    club_id = int(club_id)
    # Club 1 is the legacy Example Club migration and already owns its original
    # reporting/economy history.
    if club_id == 1:
        return {"attempted": False, "processed_months": 0, "complete": True}

    onboarding = load_onboarding_state(club_id)
    if onboarding and onboarding.get("historical_backfill_completed_at"):
        # A completed installation must never re-run its historical economy
        # pass merely because it performs another ordinary club sync.
        return {"attempted": False, "processed_months": 0, "complete": True}

    current_key = month_key(
        effective_data_date().year,
        effective_data_date().month,
    )
    expected_months = [
        month_key(year, month)
        for year, month in get_history_months(effective_data_date())
        if month_key(year, month) != current_key
    ]
    available_months = [
        month
        for month in expected_months
        if month in historical_months and snapshot_is_finalized(club_id, month)
    ]
    touch_historical_backfill(club_id, completed=False)

    processed_months = 0
    processed_keys = set()
    for month in available_months:
        awards = monthly_awards.get(month)
        if not awards:
            awards = calculate_awards(month, historical_months, members_db)
            if not awards:
                continue
            monthly_awards[month] = awards
            save_monthly_awards(club_id, monthly_awards)

        report = monthly_reports.get(month)
        if not report or not report.get("historical_onboarding_backfill"):
            report = generate_monthly_report(
                month,
                monthly_awards,
                {},
                members_db,
                {},
                club_history,
                historical_months[month],
                weekly_results={},
                suppress_discipline=True,
            )
            if report is None:
                continue
            report["historical_onboarding_backfill"] = True
            report["suppress_delivery"] = True
            monthly_reports[month] = report
            save_report(
                club_id,
                f"monthly-{month}",
                "monthly",
                month,
                report,
            )

        _apply_monthly_award_counters(club_id, month, awards, members_db)
        process_monthly_report_economy(
            month_key=month,
            report=report,
            club_id=club_id,
            allow_historical_backfill=True,
        )
        processed_months += 1
        processed_keys.add(month)

    complete = processed_keys == set(expected_months)
    touch_historical_backfill(club_id, completed=complete)
    return {
        "attempted": True,
        "processed_months": processed_months,
        "complete": complete,
        "missing_months": sorted(set(expected_months) - processed_keys),
    }


def reconcile_completed_monthly_reports(
    *,
    club_id,
    historical_months,
    members_db,
    monthly_awards,
    monthly_reports,
    strikes_db,
    monthly_strike_history,
    club_history,
    weekly_results,
    policy_snapshots,
):
    """Create any missing finalized-month award and report records.

    A report can be absent if a club was offline at a month boundary or the
    source did not publish the final snapshot until after the active month had
    changed. Reconcile every truly completed, finalized month so the normal
    sync repairs that gap without recreating already stored reports.
    """
    reconciled_months = []
    for month in sorted(historical_months):
        history_data = historical_months[month]
        if not month_is_complete(historical_months, month):
            # An unposted report for a month that is still live must not be
            # allowed to survive a source correction or date rollover.
            if month in monthly_reports:
                monthly_reports.pop(month, None)
                delete_unposted_report(club_id, f"monthly-{month}")
            continue
        if not snapshot_is_finalized(club_id, month):
            continue

        awards = monthly_awards.get(month)
        if not awards:
            awards = calculate_awards(month, historical_months, members_db)
            if not awards:
                continue
            monthly_awards[month] = awards
            save_monthly_awards(club_id, monthly_awards)

        if month not in monthly_reports:
            week4_policy = policy_snapshots.get(f"{month}-week4")
            report = generate_monthly_report(
                month,
                monthly_awards,
                strikes_db,
                members_db,
                monthly_strike_history,
                club_history,
                history_data,
                weekly_results,
                (
                    2
                    if week4_policy is None
                    else week4_policy.consecutive_strikes_to_flag
                ),
            )
            if report is not None:
                monthly_reports[month] = report
                save_report(
                    club_id,
                    f"monthly-{month}",
                    "monthly",
                    month,
                    report,
                )
                reconciled_months.append(month)

        _apply_monthly_award_counters(
            club_id,
            month,
            awards,
            members_db,
        )
    return reconciled_months


def day_has_data(history_data, day_index):
    for member in history_data["members"]:
        if (
            day_index < len(member["daily_fans"])
            and member["daily_fans"][day_index] != 0
        ):
            return True
    return False


def day_has_been_reached(history_data, day_index):
    """Return whether the source has started updating the requested data day."""
    try:
        day_index = int(day_index)
    except (TypeError, ValueError):
        return False
    members = history_data.get("members", [])
    if not members:
        return False
    target_year = None
    target_month = None
    for member in members:
        try:
            target_year = int(member.get("year"))
            target_month = int(member.get("month"))
            break
        except (TypeError, ValueError):
            continue
    if target_year is not None and target_month is not None:
        try:
            target_date = date(target_year, target_month, day_index)
        except ValueError:
            return False
        timestamp_found = False
        for member in members:
            raw_updated = str(member.get("last_updated") or "").strip()
            if not raw_updated:
                continue
            try:
                updated = datetime.fromisoformat(
                    raw_updated.replace("Z", "+00:00")
                ).astimezone(CLUB_TIMEZONE)
            except (TypeError, ValueError):
                continue
            timestamp_found = True
            updated_data_date = (
                updated - timedelta(hours=DATA_DAY_ROLLOVER_HOUR)
            ).date()
            if updated_data_date >= target_date:
                return True
        if timestamp_found:
            return False
    return day_has_data(history_data, day_index)


def week_is_complete(history_lookup, month_key, week_key):
    week_end_indexes = {"week1": 7, "week2": 14, "week3": 21, "week4": 28}
    history_data = history_lookup.get(month_key)
    if not history_data:
        return False
    year, month = map(int, month_key.split("-"))
    days_in_month = calendar.monthrange(year, month)[1]
    if week_key == "week5":
        end_index = days_in_month
    else:
        end_index = week_end_indexes[week_key]
    #
    # For Weeks 1–3, and Week 4 in months
    # with at least 29 days, the week is only
    # finished once a later day has live data.
    #
    next_index = end_index + 1
    if next_index <= days_in_month:
        return day_has_been_reached(history_data, next_index)
    #
    # February with 28 days:
    # Week 4 ends on Day 28, so wait until the
    # following month's live data begins.
    #
    if month == 12:
        next_month_key = f"{year + 1}-01"
    else:
        next_month_key = f"{year}-{month + 1:02d}"
    next_month_data = history_lookup.get(next_month_key)
    if not next_month_data:
        return False
    #
    # Index 1 is Day 1.
    #
    return day_has_been_reached(next_month_data, 1)


def month_is_complete(history_lookup, month_key):
    year, month = map(int, month_key.split("-"))
    final_day = calendar.monthrange(year, month)[1]
    return effective_data_date() > date(year, month, final_day)


def select_available_sync_data(live_data, historical_months):
    """Use preserved members without discarding newer circle metadata."""
    if isinstance(live_data, dict) and live_data.get("members"):
        return live_data, False

    newest_circle = None
    if isinstance(live_data, dict) and isinstance(live_data.get("circle"), dict):
        newest_circle = live_data["circle"]

    for month_key in sorted(historical_months, reverse=True):
        month_data = historical_months[month_key]
        if newest_circle is None and isinstance(month_data, dict):
            candidate_circle = month_data.get("circle")
            if isinstance(candidate_circle, dict):
                newest_circle = candidate_circle
        if isinstance(month_data, dict) and month_data.get("members"):
            selected_data = copy.deepcopy(month_data)
            if newest_circle is not None:
                selected_data["circle"] = copy.deepcopy(newest_circle)
            return selected_data, True
    return None, True


def sync(*, live_data=None, config_override=None, club_id=1):
    club_id = int(club_id)
    if club_id == 1:
        require_legacy_state_imported(Path(__file__).resolve().parents[1], club_id)
    print("Downloading club data...")
    if config_override is None:
        config = require_project_config(
            "api_key",
            "circle_id",
            "pass_quota",
            "warning_quota",
        )
    else:
        config = dict(config_override)
    if live_data is None:
        live_data = get_circle_data(circle_id=config["circle_id"])
    historical_months = load_historical_months(club_id)
    data, using_preserved_data = select_available_sync_data(
        live_data,
        historical_months,
    )
    if data is None:
        return (
            "uma.moe has not published current member data yet, and no "
            "preserved club snapshot is available. Sync was safely deferred."
        )
    if using_preserved_data:
        print(
            "[SYNC] Current-month member data is not published yet. "
            "Using the newest preserved snapshot to finalize due reports."
        )
    history_lookup = historical_months
    pass_quota = config["pass_quota"]
    context = get_club_context_by_club_id(club_id)
    if context is None:
        raise ValueError(f"Club {club_id} has no approved Discord installation.")
    members_db = load_members(club_id)
    future_excused = load_future_excuses(club_id)
    today = effective_data_date().isoformat()
    for viewer_id, start_date in list(future_excused.items()):
        if today >= start_date:
            if viewer_id in members_db:
                members_db[viewer_id]["excused"] = True
            del future_excused[viewer_id]
    save_future_excuses(club_id, future_excused)
    weekly_results = load_weekly_results(club_id)
    strikes_db = load_strikes(club_id)
    monthly_strike_history = load_monthly_discipline(club_id)
    monthly_awards = load_monthly_awards(club_id)
    monthly_reports = load_monthly_reports(club_id)
    weekly_reports = load_weekly_reports(club_id)
    join_dates = find_join_dates(historical_months)
    members_db, veteran_count, left_count, new_count = update_member_database(
        data,
        members_db,
        join_dates=join_dates,
    )
    for viewer_id, join_date in join_dates.items():
        if viewer_id in members_db:
            if not members_db[viewer_id]["join_date"]:
                members_db[viewer_id]["join_date"] = join_date
    today_date = effective_data_date()
    for viewer_id, member in members_db.items():
        if not member.get("new_member_auto_excuse", False):
            continue
        excuse_until_text = member.get("new_member_excuse_until")
        if not excuse_until_text:
            continue
        try:
            excuse_until = datetime.strptime(excuse_until_text, "%Y-%m-%d").date()
        except ValueError:
            continue
        if today_date < excuse_until:
            continue
        #
        # Automatic first-week exemption has ended.
        #
        member["excused"] = False
        member["new_member_auto_excuse"] = False
        member["new_member_excuse_until"] = None
        automatic_note_prefix = "Automatically excused for first quota week until "
        officer_notes = str(member.get("officer_notes", ""))
        if officer_notes.startswith(automatic_note_prefix):
            member["officer_notes"] = ""
    career_fans = calculate_career_fans(historical_months)
    for viewer_id, total in career_fans.items():
        if viewer_id in members_db:
            members_db[viewer_id]["career_fans_produced"] = total
    career_fpd = calculate_career_fpd(historical_months)
    for viewer_id, value in career_fpd.items():
        if viewer_id in members_db:
            members_db[viewer_id]["career_fpd"] = value
    current_month = f"{data['members'][0]['year']}-{data['members'][0]['month']:02d}"
    week_keys = ["week1", "week2", "week3", "week4"]
    if context.week5_quota_enabled and calendar.monthrange(
        data["members"][0]["year"], data["members"][0]["month"]
    )[1] > 28:
        week_keys.append("week5")
    completed_weeks = {
        week_key
        for week_key in week_keys
        if week_is_complete(history_lookup, current_month, week_key)
    }
    current_month_results = weekly_results.get(current_month, {})
    for week_key in week_keys:
        if week_key not in completed_weeks:
            current_month_results.pop(week_key, None)
    days_in_month = calendar.monthrange(
        data["members"][0]["year"], data["members"][0]["month"]
    )[1]
    for week_key in sorted(completed_weeks):
        week_number = int(week_key.removeprefix("week"))
        policy = resolve_week_policy(context, current_month, week_number)
        weekly_results = record_weekly_results(
            data,
            weekly_results,
            members_db,
            config,
            {week_key},
            week_policies={week_key: policy},
            days_in_month=days_in_month,
        )
        # Persist each week before calculating the next one so Fans Coverage
        # can use the immediately preceding immutable result.
        save_weekly_results(club_id, weekly_results)
        resolve_week_policy(context, current_month, week_number, finalize=True)
    policy_snapshots = load_week_policy_snapshots(club_id)
    strike_thresholds = {
        record_id: policy.consecutive_strikes_to_flag
        for record_id, policy in policy_snapshots.items()
    }
    strikes_db = process_strikes(
        weekly_results,
        strikes_db,
        strike_thresholds,
    )
    if "week4" in weekly_results.get(current_month, {}):
        week4_policy = policy_snapshots.get(f"{current_month}-week4")
        discipline = build_week4_discipline_snapshot(
            current_month,
            weekly_results,
            2 if week4_policy is None else week4_policy.consecutive_strikes_to_flag,
        )
        monthly_strike_history[current_month] = discipline["strike_count"]
    club_history = load_rank_history(club_id)
    for month_key, month_data in historical_months.items():
        circle = dict(month_data.get("circle", {}) or {})
        historical_rank = circle.get("monthly_rank", circle.get("rank"))
        try:
            historical_rank = int(historical_rank)
        except (TypeError, ValueError):
            historical_rank = None
        if historical_rank is not None and historical_rank > 0:
            club_history[month_key] = {"rank": historical_rank}
    current_circle = dict(data.get("circle", {}) or {})
    current_rank = current_circle.get("monthly_rank", current_circle.get("rank"))
    try:
        current_rank = int(current_rank)
    except (TypeError, ValueError):
        current_rank = None
    if current_rank is not None and current_rank > 0:
        club_history[current_month] = {"rank": current_rank}
    awards = calculate_awards(current_month, historical_months, members_db)
    if awards:
        monthly_awards[current_month] = awards
    historical_backfill = apply_historical_onboarding_backfill(
        club_id=club_id,
        historical_months=historical_months,
        members_db=members_db,
        monthly_awards=monthly_awards,
        monthly_reports=monthly_reports,
        club_history=club_history,
    )
    if historical_backfill["attempted"]:
        missing_suffix = (
            ""
            if historical_backfill["complete"]
            else " | waiting for " + ", ".join(historical_backfill["missing_months"])
        )
        print(
            "[HISTORICAL ONBOARDING] "
            f"months={historical_backfill['processed_months']} | "
            f"complete={historical_backfill['complete']}"
            f"{missing_suffix}"
        )
    for month_key in sorted(weekly_results.keys()):
        history_data = history_lookup.get(month_key)
        if not history_data:
            continue
        for week_key in ["week1", "week2", "week3", "week4", "week5"]:
            if week_key not in weekly_results[month_key]:
                continue
            if not week_is_complete(history_lookup, month_key, week_key):
                report_id = f"{month_key}-{week_key}"
                weekly_reports.pop(report_id, None)
                delete_unposted_report(club_id, report_id)
                continue
            report_id = f"{month_key}-{week_key}"
            if report_id in weekly_reports:
                continue
            policy = policy_snapshots.get(f"{month_key}-{week_key}")
            if policy is None:
                policy = resolve_week_policy(
                    context,
                    month_key,
                    int(week_key.removeprefix("week")),
                    finalize=True,
                )
                policy_snapshots[f"{month_key}-{week_key}"] = policy
            report = generate_weekly_report(
                month_key,
                week_key,
                weekly_results,
                strikes_db,
                members_db,
                data,
                club_history,
                pass_quota,
                policy,
            )
            if report:
                weekly_reports[report_id] = report
                save_report(
                    club_id,
                    report_id,
                    "weekly",
                    month_key,
                    report,
                )
    reconciled_months = reconcile_completed_monthly_reports(
        club_id=club_id,
        historical_months=history_lookup,
        members_db=members_db,
        monthly_awards=monthly_awards,
        monthly_reports=monthly_reports,
        strikes_db=strikes_db,
        monthly_strike_history=monthly_strike_history,
        club_history=club_history,
        weekly_results=weekly_results,
        policy_snapshots=policy_snapshots,
    )
    if reconciled_months:
        print(
            "[MONTHLY REPORT RECONCILIATION] Created missing report(s): "
            + ", ".join(reconciled_months)
        )
    save_members(club_id, members_db, preserve_awards=True)
    save_weekly_results(club_id, weekly_results)
    save_strikes(club_id, strikes_db)
    save_monthly_awards(club_id, monthly_awards)
    save_monthly_discipline(club_id, monthly_strike_history)
    save_rank_history(club_id, club_history)
    total_members = veteran_count + new_count
    flagged_count = 0
    for viewer_id, player in strikes_db.items():
        member = members_db.get(str(viewer_id), {})
        if player["needs_removal"] and member.get("status") != "left":
            flagged_count += 1
    print()
    print(f"Club: {data['circle']['name']}")
    print(f"Rank: #{data['circle']['monthly_rank']}")
    print()
    print(f"Total Members: {total_members}")
    print(f"Veteran Members: {veteran_count}")
    print(f"New Members: {new_count}")
    print(f"Left Members: {left_count}")
    print()
    print(f"Players Flagged For Review: {flagged_count}")
    print()
    if using_preserved_data:
        return (
            "Current-month member data is not published yet. Due reports "
            "were processed from the newest preserved snapshot."
        )
    return "Club data and due reports were processed successfully."


async def sync_async(
    *,
    circle_id=None,
    club_id=None,
    pass_quota=None,
    warning_quota=None,
):
    required_fields = ["api_key"]
    if circle_id is None:
        required_fields.append("circle_id")
    if pass_quota is None:
        required_fields.append("pass_quota")
    if warning_quota is None:
        required_fields.append("warning_quota")
    config = require_project_config(*required_fields)
    if circle_id is None:
        circle_id = config["circle_id"]
    if pass_quota is None:
        pass_quota = config["pass_quota"]
    if warning_quota is None:
        warning_quota = config["warning_quota"]
    snapshot = await get_circle_snapshot(
        circle_id=circle_id,
        club_id=club_id,
    )
    if club_id is not None and not snapshot.stale:
        circle = snapshot.payload.get("circle", {})
        if isinstance(circle, dict):
            if circle.get("archived") is True:
                await asyncio.to_thread(
                    suspend_provider_archived_club,
                    int(club_id),
                    detected_at=snapshot.fetched_at.isoformat(),
                )
                return (
                    "uma.moe reports that this club is archived. Its bot "
                    "installation was suspended for review; no club data "
                    "was deleted."
                )
            if circle.get("leader_viewer_id"):
                await asyncio.to_thread(
                    detect_leader_change,
                    int(club_id),
                    circle["leader_viewer_id"],
                    detected_at=snapshot.fetched_at.isoformat(),
                )
    result = await asyncio.to_thread(
        sync,
        live_data=snapshot.payload,
        club_id=1 if club_id is None else int(club_id),
        config_override={
            "api_key": config["api_key"],
            "circle_id": circle_id,
            "pass_quota": int(pass_quota),
            "warning_quota": int(warning_quota),
        },
    )
    if snapshot.stale:
        return (
            f"{result}\n\n"
            f"⚠️ uma.moe could not be refreshed, so a valid cached snapshot "
            f"from {snapshot.age_text} ago was used."
        )
    return result


if __name__ == "__main__":
    sync()
