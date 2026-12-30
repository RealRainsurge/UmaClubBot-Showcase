import json

from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .game_config import (
    WEEKLY_PLACEMENT_REWARDS,
    WEEKLY_QUOTA_PENALTY_RATE,
    WEEKLY_QUOTA_POSITIVE_RATE,
    WEEKLY_QUOTA_REWARD_START_PERCENTAGE,
)
from .reward_periods import (
    parse_timestamp,
    period_can_be_rewarded,
    weekly_period_completed_at,
)
from .reward_report_processing import (
    list_processed_reward_report_keys,
    mark_reward_report_processed,
    reward_report_is_processed,
)


def calculate_weekly_quota_adjustment(
    percentage,
    excused=False,
):
    percentage = max(
        0.0,
        float(percentage),
    )
    if percentage >= WEEKLY_QUOTA_REWARD_START_PERCENTAGE:
        adjustment = round(
            (percentage - WEEKLY_QUOTA_REWARD_START_PERCENTAGE)
            * WEEKLY_QUOTA_POSITIVE_RATE
        )
    else:
        adjustment = -round(
            (WEEKLY_QUOTA_REWARD_START_PERCENTAGE - percentage)
            * WEEKLY_QUOTA_PENALTY_RATE
        )
    if excused and adjustment < 0:
        return 0
    return int(adjustment)


def get_economy_launch_timestamp():
    with database_connection() as connection:
        row = connection.execute("""
            SELECT value
            FROM game_metadata
            WHERE key = 'economy_launch_timestamp'
            """).fetchone()
    if row is None:
        return None
    try:
        return parse_timestamp(row["value"])
    except (TypeError, ValueError):
        return None


def report_is_after_economy_launch(
    report,
):
    launch = get_economy_launch_timestamp()
    try:
        completed_at = weekly_period_completed_at(
            report.get("month"),
            report.get("week"),
        )
    except ValueError:
        return False
    return period_can_be_rewarded(completed_at, launch)


def build_weekly_economy_snapshot(
    *,
    report,
    weekly_member_rows,
    pass_quota,
):
    economy_members = []
    for member in weekly_member_rows:
        weekly_gain = max(0, int(member.get("weekly_gain", 0)))
        if pass_quota > 0:
            percentage = weekly_gain / pass_quota * 100
        else:
            percentage = 0.0
        economy_members.append(
            {
                "viewer_id": str(member.get("viewer_id")),
                "name": member.get("name", "Unknown"),
                "weekly_gain": weekly_gain,
                "quota_percentage": percentage,
                "excused": bool(member.get("excused", False)),
            }
        )
    report["economy_members"] = economy_members
    report["pass_quota_snapshot"] = int(pass_quota)
    report.setdefault("created_at", utc_now_string())
    return report


def _get_linked_user_id(
    connection,
    viewer_id,
):
    row = connection.execute(
        """
        SELECT user_id
        FROM players
        WHERE
            club_viewer_id = ?
            OR (
                club_viewer_id IS NULL
                AND last_viewer_id = ?
            )
        ORDER BY
            CASE
                WHEN club_viewer_id = ? THEN 0
                ELSE 2
            END
        LIMIT 1
        """,
        (
            str(viewer_id),
            str(viewer_id),
            str(viewer_id),
        ),
    ).fetchone()
    if row is None:
        return None
    return int(row["user_id"])


def _reward_exists(
    connection,
    reward_id,
):
    row = connection.execute(
        """
        SELECT reward_id
        FROM reward_history
        WHERE reward_id = ?
        """,
        (reward_id,),
    ).fetchone()
    return row is not None


def _record_reward_history(
    connection,
    *,
    reward_id,
    user_id,
    reward_type,
    reward_data,
    source_club_id,
    source_period_key,
    now,
):
    connection.execute(
        """
        INSERT INTO reward_history (
            reward_id,
            user_id,
            reward_type,
            reward_tier,
            reward_data,
            source_club_id,
            source_period_key,
            created_at
        )
        VALUES (?, ?, ?, NULL, ?, ?, ?, ?)
        """,
        (
            str(reward_id),
            int(user_id),
            str(reward_type),
            json.dumps(reward_data, ensure_ascii=False),
            int(source_club_id),
            str(source_period_key),
            now,
        ),
    )


def _claim_reward_entitlement(
    connection,
    *,
    user_id,
    source_club_id,
    reward_type,
    period_key,
    reward_key,
    now,
):
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO club_reward_entitlements (
            user_id, source_club_id, reward_type,
            period_key, reward_key, granted_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            int(user_id),
            int(source_club_id),
            str(reward_type),
            str(period_key),
            str(reward_key),
            now,
        ),
    )
    return cursor.rowcount == 1


def _apply_carat_adjustment(
    connection,
    *,
    user_id,
    calculated_adjustment,
    reason,
    reference_type,
    reference_id,
    source_club_id,
    source_period_key,
    now,
):
    row = lock_carat_balance(connection, user_id)
    if row is None:
        raise ValueError("Game player account not found.")
    balance_before = int(row["carats"])
    calculated_adjustment = int(calculated_adjustment)
    if calculated_adjustment < 0:
        if balance_before <= 0:
            applied_adjustment = 0
        else:
            applied_adjustment = max(calculated_adjustment, -balance_before)
    else:
        applied_adjustment = calculated_adjustment
    balance_after = balance_before + applied_adjustment
    connection.execute(
        """
        UPDATE players
        SET
            carats = ?,
            updated_at = ?
        WHERE user_id = ?
        """,
        (balance_after, now, int(user_id)),
    )
    connection.execute(
        """
        INSERT INTO carat_transactions (
            user_id,
            amount,
            balance_before,
            balance_after,
            reason,
            reference_type,
            reference_id,
            source_club_id,
            source_period_key,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(user_id),
            applied_adjustment,
            balance_before,
            balance_after,
            str(reason),
            str(reference_type),
            str(reference_id),
            int(source_club_id),
            str(source_period_key),
            now,
        ),
    )
    return {
        "calculated_adjustment": calculated_adjustment,
        "applied_adjustment": applied_adjustment,
        "balance_before": balance_before,
        "balance_after": balance_after,
    }


def _get_week_keys(
    report_id,
    report,
):
    month_key = str(report.get("month", "unknown-month"))
    week_key = str(report.get("week", report_id)).lower().replace(" ", "-")
    return (month_key, week_key)


def _get_top_three_lookup(
    report,
):
    result = {}
    for placement, player in enumerate(report.get("top_3", [])[:3], start=1):
        viewer_id = player.get("viewer_id")
        if viewer_id is None:
            continue
        result[str(viewer_id)] = placement
    return result


def _weekly_summary(report_id, *, already_processed=False):
    summary = {
        "report_id": report_id,
        "skipped": False,
        "skip_reason": None,
        "quota_rewards": 0,
        "quota_penalties": 0,
        "quota_zero_adjustments": 0,
        "placement_rewards": 0,
        "linked_players_processed": 0,
        "unlinked_players_skipped": 0,
        "total_positive_carats": 0,
        "total_negative_carats": 0,
    }
    if already_processed:
        summary["skipped"] = True
        summary["skip_reason"] = "This weekly report was already processed."
    return summary


def process_weekly_report_economy(
    *,
    report_id,
    report,
    club_id=1,
):
    club_id = int(club_id)
    summary = _weekly_summary(report_id)
    report_key = f"weekly:{report_id}"
    if reward_report_is_processed(report_key, club_id=club_id):
        return _weekly_summary(report_id, already_processed=True)
    if not report_is_after_economy_launch(report):
        summary["skipped"] = True
        summary["skip_reason"] = (
            "Report predates the economy launch or has no valid creation timestamp."
        )
        return summary
    economy_members = report.get("economy_members", [])
    if not economy_members:
        summary["skipped"] = True
        summary["skip_reason"] = "The report has no immutable economy_members snapshot."
        return summary
    month_key, week_key = _get_week_keys(report_id, report)
    expected_report_id = f"{month_key}-{week_key}"
    if str(report_id).lower() != expected_report_id.lower():
        summary["skipped"] = True
        summary["skip_reason"] = "The report period does not match its report ID."
        return summary
    top_three = _get_top_three_lookup(report)
    now = utc_now_string()
    with database_connection() as connection:
        for member in economy_members:
            viewer_id = str(member.get("viewer_id"))
            user_id = _get_linked_user_id(connection, viewer_id)
            if user_id is None:
                summary["unlinked_players_skipped"] += 1
                continue
            summary["linked_players_processed"] += 1
            percentage = float(member.get("quota_percentage", 0.0))
            excused = bool(member.get("excused", False))
            calculated_adjustment = calculate_weekly_quota_adjustment(
                percentage=percentage, excused=excused
            )
            quota_reward_id = f"weekly:{month_key}:{week_key}:quota:viewer-{viewer_id}"
            quota_reward_type = "weekly_quota"
            if not _reward_exists(connection, quota_reward_id) and _claim_reward_entitlement(
                connection,
                user_id=user_id,
                source_club_id=club_id,
                reward_type=quota_reward_type,
                period_key=report_id,
                reward_key=quota_reward_id,
                now=now,
            ):
                quota_result = _apply_carat_adjustment(
                    connection,
                    user_id=user_id,
                    calculated_adjustment=(calculated_adjustment),
                    reason=(f"Weekly quota economy — {month_key} {week_key}"),
                    reference_type=("weekly_quota"),
                    reference_id=(quota_reward_id),
                    source_club_id=club_id,
                    source_period_key=report_id,
                    now=now,
                )
                reward_data = {
                    "viewer_id": viewer_id,
                    "player_name": member.get("name", "Unknown"),
                    "weekly_gain": int(member.get("weekly_gain", 0)),
                    "quota_percentage": percentage,
                    "excused": excused,
                    **quota_result,
                }
                _record_reward_history(
                    connection,
                    reward_id=(quota_reward_id),
                    user_id=(user_id),
                    reward_type=("weekly_quota"),
                    reward_data=(reward_data),
                    source_club_id=club_id,
                    source_period_key=report_id,
                    now=now,
                )
                applied = int(quota_result["applied_adjustment"])
                if applied > 0:
                    summary["quota_rewards"] += 1
                    summary["total_positive_carats"] += applied
                elif applied < 0:
                    summary["quota_penalties"] += 1
                    summary["total_negative_carats"] += abs(applied)
                else:
                    summary["quota_zero_adjustments"] += 1
            placement = top_three.get(viewer_id)
            if placement is None:
                continue
            placement_reward = int(WEEKLY_PLACEMENT_REWARDS.get(placement, 0))
            if placement_reward <= 0:
                continue
            placement_reward_id = (
                f"weekly:"
                f"{month_key}:"
                f"{week_key}:"
                f"placement:"
                f"{placement}:"
                f"viewer-{viewer_id}"
            )
            if _reward_exists(connection, placement_reward_id):
                continue
            if not _claim_reward_entitlement(
                connection,
                user_id=user_id,
                source_club_id=club_id,
                reward_type="weekly_placement",
                period_key=report_id,
                reward_key=placement_reward_id,
                now=now,
            ):
                continue
            placement_result = _apply_carat_adjustment(
                connection,
                user_id=user_id,
                calculated_adjustment=(placement_reward),
                reason=(f"Weekly #{placement} placement — {month_key} {week_key}"),
                reference_type=("weekly_placement"),
                reference_id=(placement_reward_id),
                source_club_id=club_id,
                source_period_key=report_id,
                now=now,
            )
            _record_reward_history(
                connection,
                reward_id=(placement_reward_id),
                user_id=(user_id),
                reward_type=("weekly_placement"),
                reward_data={
                    "viewer_id": viewer_id,
                    "player_name": member.get("name", "Unknown"),
                    "placement": placement,
                    "reward": placement_reward,
                    **placement_result,
                },
                source_club_id=club_id,
                source_period_key=report_id,
                now=now,
            )
            summary["placement_rewards"] += 1
            summary["total_positive_carats"] += placement_reward
        mark_reward_report_processed(
            connection,
            report_key=report_key,
            report_type="weekly",
            club_id=club_id,
        )
    return summary


def process_pending_weekly_economy_rewards(
    weekly_reports,
    club_id=1,
):
    if not weekly_reports:
        return []
    processed_keys = list_processed_reward_report_keys(club_id)
    summaries = []
    for report_id in sorted(weekly_reports):
        if f"weekly:{report_id}" in processed_keys:
            summaries.append(_weekly_summary(report_id, already_processed=True))
            continue
        summaries.append(
            process_weekly_report_economy(
                report_id=report_id,
                report=weekly_reports[report_id],
                club_id=club_id,
            )
        )
    return summaries
