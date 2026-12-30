"""Club-scoped quota, discipline, overtime, and Fans Coverage policy."""

import calendar
import json
import math
from dataclasses import dataclass

from .club_context import record_audit_event
from .database import database_connection, utc_now_string


@dataclass(frozen=True)
class EffectiveWeekPolicy:
    club_id: int
    period_key: str
    week_number: int
    base_pass_quota: int
    base_warning_quota: int
    warning_zone_enabled: bool
    pass_quota: int
    warning_quota: int
    coverage_surcharge: int
    coverage_source_period_key: str | None
    coverage_source_week_key: str | None
    consecutive_strikes_to_flag: int
    overtime_rank_threshold: int | None
    finalized: bool


def _parse_period_key(period_key):
    year_text, month_text = str(period_key).split("-", 1)
    year = int(year_text)
    month = int(month_text)
    if month < 1 or month > 12:
        raise ValueError("Invalid quota period.")
    return year, month


def week_number_for_day(day, *, days_in_month, week5_enabled):
    day = int(day)
    days_in_month = int(days_in_month)
    if day < 1 or day > days_in_month:
        raise ValueError("The data day is outside the selected month.")
    if day <= 28:
        return ((day - 1) // 7) + 1
    if week5_enabled and days_in_month > 28:
        return 5
    return None


def week5_threshold(base_quota, *, days_in_month):
    remaining_days = max(0, int(days_in_month) - 28)
    if remaining_days == 0:
        return 0
    return round(int(base_quota) * ((remaining_days - 0.5) / 7))


def _base_thresholds(context, period_key, week_number):
    year, month = _parse_period_key(period_key)
    days_in_month = calendar.monthrange(year, month)[1]
    if int(week_number) == 5:
        if not context.week5_quota_enabled or days_in_month <= 28:
            raise ValueError("Week 5 quota is disabled for this club or month.")
        pass_quota = week5_threshold(
            context.pass_quota,
            days_in_month=days_in_month,
        )
        warning_quota = week5_threshold(
            context.warning_quota,
            days_in_month=days_in_month,
        )
    elif 1 <= int(week_number) <= 4:
        pass_quota = int(context.pass_quota)
        warning_quota = int(context.warning_quota)
    else:
        raise ValueError("Quota week must be between 1 and 5.")
    if not context.warning_zone_enabled:
        warning_quota = pass_quota
    return pass_quota, warning_quota


def _row_to_policy(row):
    return EffectiveWeekPolicy(
        club_id=int(row["club_id"]),
        period_key=str(row["period_key"]),
        week_number=int(str(row["week_key"]).removeprefix("week")),
        base_pass_quota=int(row["base_pass_quota"]),
        base_warning_quota=int(row["base_warning_quota"]),
        warning_zone_enabled=bool(row["warning_zone_enabled"]),
        pass_quota=int(row["effective_pass_quota"]),
        warning_quota=int(row["effective_warning_quota"]),
        coverage_surcharge=int(row["coverage_surcharge"]),
        coverage_source_period_key=row["coverage_source_period_key"],
        coverage_source_week_key=row["coverage_source_week_key"],
        consecutive_strikes_to_flag=int(row["consecutive_strikes_to_flag"]),
        overtime_rank_threshold=row["overtime_rank_threshold"],
        finalized=row["finalized_at"] is not None,
    )


def _previous_finalized_policy(connection, club_id, period_key, week_key):
    return connection.execute(
        """
        SELECT *
        FROM club_week_policy_snapshots
        WHERE club_id = ? AND finalized_at IS NOT NULL
          AND (period_key < ? OR (period_key = ? AND week_key < ?))
        ORDER BY period_key DESC,
                 CAST(substr(week_key, 5) AS INTEGER) DESC
        LIMIT 1
        """,
        (int(club_id), str(period_key), str(period_key), str(week_key)),
    ).fetchone()


def _coverage_surcharge(connection, context, period_key, week_key):
    if not context.fans_coverage_enabled:
        return 0, None, None
    source = _previous_finalized_policy(
        connection,
        context.club_id,
        period_key,
        week_key,
    )
    if source is None:
        return 0, None, None
    weekly_row = connection.execute(
        """
        SELECT payload_json
        FROM club_weekly_state
        WHERE club_id = ? AND period_key = ? AND week_key = ?
          AND finalized_at IS NOT NULL
        """,
        (
            int(context.club_id),
            source["period_key"],
            source["week_key"],
        ),
    ).fetchone()
    if weekly_row is None:
        return 0, None, None
    active_rows = connection.execute(
        """
        SELECT viewer_id
        FROM club_memberships
        WHERE club_id = ? AND left_at IS NULL
        """,
        (int(context.club_id),),
    ).fetchall()
    active_viewers = {str(row["viewer_id"]) for row in active_rows}
    if not active_viewers:
        return 0, None, None
    weekly_results = json.loads(weekly_row["payload_json"])
    source_pass_quota = int(source["effective_pass_quota"])
    total_shortfall = 0
    for viewer_id, result in weekly_results.items():
        if str(viewer_id) not in active_viewers:
            continue
        gain = max(0, int(result.get("fans", 0) or 0))
        total_shortfall += max(0, source_pass_quota - gain)
    surcharge = math.ceil(total_shortfall / len(active_viewers))
    return surcharge, str(source["period_key"]), str(source["week_key"])


def resolve_week_policy(context, period_key, week_number, *, finalize=False):
    """Return the current effective policy, freezing it when finalized."""
    week_number = int(week_number)
    week_key = f"week{week_number}"
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM club_week_policy_snapshots
            WHERE club_id = ? AND period_key = ? AND week_key = ?
            """,
            (int(context.club_id), str(period_key), week_key),
        ).fetchone()
        if row is not None and row["finalized_at"] is not None:
            return _row_to_policy(row)

        base_pass, base_warning = _base_thresholds(
            context,
            period_key,
            week_number,
        )
        surcharge, source_period, source_week = _coverage_surcharge(
            connection,
            context,
            period_key,
            week_key,
        )
        effective_pass = base_pass + surcharge
        effective_warning = (
            base_warning + surcharge
            if context.warning_zone_enabled
            else effective_pass
        )
        overtime_rank = getattr(context, f"overtime_week{week_number}_rank")
        now = utc_now_string()
        finalized_at = now if finalize else None
        connection.execute(
            """
            INSERT INTO club_week_policy_snapshots (
                club_id, period_key, week_key, base_pass_quota,
                base_warning_quota, warning_zone_enabled,
                effective_pass_quota, effective_warning_quota,
                coverage_surcharge, coverage_source_period_key,
                coverage_source_week_key, consecutive_strikes_to_flag,
                overtime_rank_threshold, calculated_at, finalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (club_id, period_key, week_key) DO UPDATE SET
                base_pass_quota = excluded.base_pass_quota,
                base_warning_quota = excluded.base_warning_quota,
                warning_zone_enabled = excluded.warning_zone_enabled,
                effective_pass_quota = excluded.effective_pass_quota,
                effective_warning_quota = excluded.effective_warning_quota,
                coverage_surcharge = excluded.coverage_surcharge,
                coverage_source_period_key = excluded.coverage_source_period_key,
                coverage_source_week_key = excluded.coverage_source_week_key,
                consecutive_strikes_to_flag = excluded.consecutive_strikes_to_flag,
                overtime_rank_threshold = excluded.overtime_rank_threshold,
                calculated_at = excluded.calculated_at,
                finalized_at = COALESCE(
                    club_week_policy_snapshots.finalized_at,
                    excluded.finalized_at
                )
            WHERE club_week_policy_snapshots.finalized_at IS NULL
            """,
            (
                int(context.club_id),
                str(period_key),
                week_key,
                base_pass,
                base_warning,
                int(context.warning_zone_enabled),
                effective_pass,
                effective_warning,
                surcharge,
                source_period,
                source_week,
                int(context.consecutive_strikes_to_flag),
                overtime_rank,
                now,
                finalized_at,
            ),
        )
        row = connection.execute(
            """
            SELECT *
            FROM club_week_policy_snapshots
            WHERE club_id = ? AND period_key = ? AND week_key = ?
            """,
            (int(context.club_id), str(period_key), week_key),
        ).fetchone()
    return _row_to_policy(row)


def load_week_policy_snapshots(club_id):
    """Load immutable and open policy snapshots keyed like YYYY-MM-weekN."""
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM club_week_policy_snapshots
            WHERE club_id = ?
            ORDER BY period_key, CAST(substr(week_key, 5) AS INTEGER)
            """,
            (int(club_id),),
        ).fetchall()
    return {
        f"{row['period_key']}-{row['week_key']}": _row_to_policy(row)
        for row in rows
    }


def update_club_policy(
    context,
    actor_discord_id,
    *,
    member_role_id,
    week5_quota_enabled,
    consecutive_strikes_to_flag,
    overtime_rank_thresholds,
    fans_coverage_enabled,
):
    """Update owner-controlled policy without rewriting finalized weeks."""
    strike_threshold = int(consecutive_strikes_to_flag)
    if strike_threshold <= 0:
        raise ValueError("The strike threshold must be at least one.")
    thresholds = list(overtime_rank_thresholds)
    if len(thresholds) != 5:
        raise ValueError("Exactly five overtime thresholds are required.")
    normalized_thresholds = []
    for threshold in thresholds:
        if threshold is None:
            normalized_thresholds.append(None)
            continue
        threshold = int(threshold)
        if threshold <= 0:
            raise ValueError("Overtime rank thresholds must be positive.")
        normalized_thresholds.append(threshold)
    normalized_member_role_id = (
        None if member_role_id is None else str(member_role_id)
    )
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE guild_installations
            SET member_role_id = ?, week5_quota_enabled = ?,
                consecutive_strikes_to_flag = ?,
                overtime_week1_rank = ?, overtime_week2_rank = ?,
                overtime_week3_rank = ?, overtime_week4_rank = ?,
                overtime_week5_rank = ?, fans_coverage_enabled = ?,
                updated_at = ?
            WHERE installation_id = ? AND club_id = ?
            """,
            (
                normalized_member_role_id,
                int(bool(week5_quota_enabled)),
                strike_threshold,
                *normalized_thresholds,
                int(bool(fans_coverage_enabled)),
                now,
                int(context.installation_id),
                int(context.club_id),
            ),
        )
        record_audit_event(
            "club_policy_changed",
            context=context,
            actor_discord_id=actor_discord_id,
            target_type="installation",
            target_id=context.installation_id,
            details={
                "member_role_id": normalized_member_role_id,
                "week5_quota_enabled": bool(week5_quota_enabled),
                "consecutive_strikes_to_flag": strike_threshold,
                "overtime_rank_thresholds": normalized_thresholds,
                "fans_coverage_enabled": bool(fans_coverage_enabled),
            },
            connection=connection,
        )
