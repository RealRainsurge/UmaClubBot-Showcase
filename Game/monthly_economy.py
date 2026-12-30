import json

from .carat_balance import apply_carat_delta
from .database import database_connection, utc_now_string
from .game_config import (
    MONTHLY_CLUB_RANK_REWARDS,
    MONTHLY_PODIUM_REWARDS,
    MONTHLY_SPECIAL_AWARD_REWARD,
)
from .reward_periods import (
    monthly_period_completed_at,
    parse_timestamp,
    period_can_be_rewarded,
)
from .reward_report_processing import (
    list_processed_reward_report_keys,
    mark_reward_report_processed,
    reward_report_is_processed,
)

NON_AWARD_KEYS = {
    "MVP",
    "winner",
    "runner_up",
    "third",
    "fans",
    "day",
    "score",
    "month",
}


def get_club_tier(rank):
    rank = int(rank)
    if rank <= 10:
        return "SS"
    if rank <= 50:
        return "S+"
    if rank <= 100:
        return "S"
    if rank <= 500:
        return "A+"
    if rank <= 1000:
        return "A"
    if rank <= 3000:
        return "B+"
    if rank <= 5000:
        return "B"
    if rank <= 7000:
        return "C+"
    if rank <= 10000:
        return "C"
    return "D+"


def build_monthly_economy_snapshot(
    *,
    report,
    members,
):
    rank = report.get("club_rank")
    if rank is None:
        raise ValueError("Monthly report must contain club_rank.")
    report["club_tier"] = get_club_tier(rank)
    report["economy_members"] = [
        {
            "viewer_id": str(member.get("viewer_id")),
            "name": member.get("name", "Unknown"),
        }
        for member in members
        if member.get("viewer_id") is not None
    ]
    report.setdefault(
        "created_at",
        utc_now_string(),
    )
    return report


def _get_economy_launch_timestamp():
    with database_connection() as connection:
        row = connection.execute("""
            SELECT value
            FROM game_metadata
            WHERE key = 'economy_launch_timestamp'
            """).fetchone()
    if row is None:
        return None
    return parse_timestamp(row["value"])


def report_is_after_economy_launch(report):
    launch = _get_economy_launch_timestamp()
    try:
        completed_at = monthly_period_completed_at(report.get("month"))
    except ValueError:
        return False
    return period_can_be_rewarded(completed_at, launch)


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
        (str(reward_id),),
    ).fetchone()
    return row is not None


def _apply_positive_carat_reward(
    connection,
    *,
    user_id,
    amount,
    reason,
    reference_type,
    reference_id,
    source_club_id,
    source_period_key,
    now,
):
    amount = int(amount)
    if amount <= 0:
        return {
            "amount": 0,
            "balance_before": None,
            "balance_after": None,
        }
    balances = apply_carat_delta(connection, user_id, amount, now)
    if balances is None:
        raise ValueError("Game player account not found.")
    balance_before, balance_after = balances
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
            amount,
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
        "amount": amount,
        "balance_before": balance_before,
        "balance_after": balance_after,
    }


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
            json.dumps(
                reward_data,
                ensure_ascii=False,
            ),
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


def _award_one_reward(
    connection,
    *,
    reward_id,
    user_id,
    amount,
    reason,
    reward_type,
    reward_data,
    source_club_id,
    source_period_key,
    now,
):
    if _reward_exists(
        connection,
        reward_id,
    ):
        return False
    if not _claim_reward_entitlement(
        connection,
        user_id=user_id,
        source_club_id=source_club_id,
        reward_type=reward_type,
        period_key=source_period_key,
        reward_key=reward_id,
        now=now,
    ):
        return False
    result = _apply_positive_carat_reward(
        connection,
        user_id=user_id,
        amount=amount,
        reason=reason,
        reference_type=reward_type,
        reference_id=reward_id,
        source_club_id=source_club_id,
        source_period_key=source_period_key,
        now=now,
    )
    _record_reward_history(
        connection,
        reward_id=reward_id,
        user_id=user_id,
        reward_type=reward_type,
        reward_data={
            **reward_data,
            **result,
        },
        source_club_id=source_club_id,
        source_period_key=source_period_key,
        now=now,
    )
    return True


def _queue_historical_onboarding_reward(
    connection,
    *,
    source_club_id,
    viewer_id,
    reward_type,
    period_key,
    reward_key,
    amount,
    reason,
    reward_data,
    now,
):
    """Queue a verified historical reward until its trainer links Discord.

    Ordinary reports intentionally do not back-pay a player who links later.
    A one-time installation backfill is different: every historical roster
    member earned the rank reward and any recorded award reward before the
    club had an opportunity to link them.
    """
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO club_pending_historical_rewards (
            source_club_id, viewer_id, reward_type, period_key, reward_key,
            amount, reason, reward_data, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(source_club_id),
            str(viewer_id),
            str(reward_type),
            str(period_key),
            str(reward_key),
            int(amount),
            str(reason),
            json.dumps(reward_data, ensure_ascii=False),
            now,
        ),
    )
    return cursor.rowcount == 1


def claim_pending_historical_monthly_rewards(*, user_id, viewer_id):
    """Grant queued onboarding rewards to a newly linked trainer once."""
    claimed = 0
    already_resolved = 0
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT pending_reward_id, source_club_id, viewer_id, reward_type,
                   period_key, reward_key, amount, reason, reward_data,
                   created_at
            FROM club_pending_historical_rewards
            WHERE viewer_id = ?
            ORDER BY pending_reward_id
            """,
            (str(viewer_id),),
        ).fetchall()
        for row in rows:
            reward_key = str(row["reward_key"])
            # A reward can only have been paid under this immutable key once.
            # If a prior recovery already granted it, discard the stale queue
            # record rather than retaining an unclaimable entry forever.
            already_paid = _reward_exists(connection, reward_key)
            paid = False
            if not already_paid:
                try:
                    reward_data = json.loads(row["reward_data"])
                except (TypeError, ValueError):
                    reward_data = {}
                paid = _award_one_reward(
                    connection,
                    reward_id=reward_key,
                    user_id=int(user_id),
                    amount=int(row["amount"]),
                    reason=str(row["reason"]),
                    reward_type=str(row["reward_type"]),
                    reward_data=reward_data,
                    source_club_id=int(row["source_club_id"]),
                    source_period_key=str(row["period_key"]),
                    now=utc_now_string(),
                )
            if paid or already_paid:
                connection.execute(
                    "DELETE FROM club_pending_historical_rewards WHERE pending_reward_id = ?",
                    (int(row["pending_reward_id"]),),
                )
                if paid:
                    claimed += 1
                else:
                    already_resolved += 1
    return {"claimed": claimed, "already_resolved": already_resolved}


def _extract_special_award_winner(
    award_value,
):
    if isinstance(award_value, dict):
        return award_value.get("winner")
    return award_value


def _monthly_summary(month_key, *, already_processed=False):
    summary = {
        "month": month_key,
        "skipped": False,
        "skip_reason": None,
        "club_tier_rewards": 0,
        "podium_rewards": 0,
        "special_award_rewards": 0,
        "ineligible_awards_skipped": 0,
        "unlinked_players_skipped": 0,
        "unlinked_players_queued": 0,
        "total_carats_distributed": 0,
    }
    if already_processed:
        summary["skipped"] = True
        summary["skip_reason"] = "This monthly report was already processed."
    return summary


def process_monthly_report_economy(
    *,
    month_key,
    report,
    club_id=1,
    allow_historical_backfill=False,
):
    club_id = int(club_id)
    report_key = f"monthly:{month_key}"
    summary = _monthly_summary(month_key)
    if reward_report_is_processed(report_key, club_id=club_id):
        return _monthly_summary(month_key, already_processed=True)
    if str(report.get("month")) != str(month_key):
        summary["skipped"] = True
        summary["skip_reason"] = "The report month does not match its report key."
        return summary
    if not allow_historical_backfill and not report_is_after_economy_launch(report):
        summary["skipped"] = True
        summary["skip_reason"] = (
            "The monthly reward period predates the economy launch, is incomplete, "
            "or has an invalid month."
        )
        return summary
    economy_members = report.get(
        "economy_members",
        [],
    )
    if not economy_members:
        summary["skipped"] = True
        summary["skip_reason"] = (
            "The monthly report has no immutable economy_members snapshot."
        )
        return summary
    eligible_viewer_ids = {
        str(member.get("viewer_id"))
        for member in economy_members
        if member.get("viewer_id") is not None
    }
    club_tier = report.get("club_tier")
    if not club_tier:
        rank = report.get("club_rank")
        if rank is None:
            summary["skipped"] = True
            summary["skip_reason"] = "The monthly report has no club rank."
            return summary
        club_tier = get_club_tier(rank)
    tier_reward = int(
        MONTHLY_CLUB_RANK_REWARDS.get(
            club_tier,
            0,
        )
    )
    awards = report.get("awards", {})
    now = utc_now_string()
    with database_connection() as connection:
        def award_or_queue(
            *,
            viewer_id,
            reward_id,
            amount,
            reason,
            reward_type,
            reward_data,
        ):
            user_id = _get_linked_user_id(connection, viewer_id)
            if user_id is None:
                summary["unlinked_players_skipped"] += 1
                if allow_historical_backfill and _queue_historical_onboarding_reward(
                    connection,
                    source_club_id=club_id,
                    viewer_id=viewer_id,
                    reward_type=reward_type,
                    period_key=month_key,
                    reward_key=reward_id,
                    amount=amount,
                    reason=reason,
                    reward_data=reward_data,
                    now=now,
                ):
                    summary["unlinked_players_queued"] += 1
                return False
            return _award_one_reward(
                connection,
                reward_id=reward_id,
                user_id=user_id,
                amount=amount,
                reason=reason,
                reward_type=reward_type,
                reward_data=reward_data,
                source_club_id=club_id,
                source_period_key=month_key,
                now=now,
            )

        # General club-tier payout.
        for member in economy_members:
            viewer_id = str(member.get("viewer_id"))
            reward_id = f"monthly:{month_key}:club-tier:viewer-{viewer_id}"
            paid = award_or_queue(
                viewer_id=viewer_id,
                reward_id=reward_id,
                amount=tier_reward,
                reason=(f"Monthly {club_tier} club-tier reward — {month_key}"),
                reward_type="monthly_club_tier",
                reward_data={
                    "viewer_id": viewer_id,
                    "player_name": member.get(
                        "name",
                        "Unknown",
                    ),
                    "month": month_key,
                    "club_tier": club_tier,
                    "reward": tier_reward,
                },
            )
            if paid:
                summary["club_tier_rewards"] += 1
                summary["total_carats_distributed"] += tier_reward
        # MVP podium.
        mvp_data = awards.get("MVP", {})
        if isinstance(mvp_data, dict):
            for podium_key in (
                "winner",
                "runner_up",
                "third",
            ):
                viewer_id = mvp_data.get(podium_key)
                if not viewer_id:
                    continue
                viewer_id = str(viewer_id)
                if viewer_id not in eligible_viewer_ids:
                    summary["ineligible_awards_skipped"] += 1
                    continue
                amount = int(
                    MONTHLY_PODIUM_REWARDS.get(
                        podium_key,
                        0,
                    )
                )
                if amount <= 0:
                    continue
                reward_id = (
                    f"monthly:{month_key}:mvp:"
                    f"{podium_key.replace('_', '-')}:"
                    f"viewer-{viewer_id}"
                )
                paid = award_or_queue(
                    viewer_id=viewer_id,
                    reward_id=reward_id,
                    amount=amount,
                    reason=(
                        "Monthly MVP "
                        f"{podium_key.replace('_', ' ')} "
                        f"reward — {month_key}"
                    ),
                    reward_type="monthly_mvp",
                    reward_data={
                        "viewer_id": viewer_id,
                        "month": month_key,
                        "placement": podium_key,
                        "reward": amount,
                    },
                )
                if paid:
                    summary["podium_rewards"] += 1
                    summary["total_carats_distributed"] += amount
        # Every other award key automatically pays the standard amount.
        for award_key, award_value in awards.items():
            if award_key in NON_AWARD_KEYS:
                continue
            viewer_id = _extract_special_award_winner(award_value)
            if not viewer_id:
                continue
            viewer_id = str(viewer_id)
            if viewer_id not in eligible_viewer_ids:
                summary["ineligible_awards_skipped"] += 1
                continue
            normalized_award_key = str(award_key).strip().lower().replace(" ", "-")
            reward_id = f"monthly:{month_key}:{normalized_award_key}:viewer-{viewer_id}"
            paid = award_or_queue(
                viewer_id=viewer_id,
                reward_id=reward_id,
                amount=MONTHLY_SPECIAL_AWARD_REWARD,
                reason=(f"Monthly {award_key} award reward — {month_key}"),
                reward_type="monthly_special_award",
                reward_data={
                    "viewer_id": viewer_id,
                    "month": month_key,
                    "award": award_key,
                    "reward": MONTHLY_SPECIAL_AWARD_REWARD,
                },
            )
            if paid:
                summary["special_award_rewards"] += 1
                summary["total_carats_distributed"] += MONTHLY_SPECIAL_AWARD_REWARD
        # Ordinary reports are permanently resolved. Historical onboarding
        # reports retain an immutable pending claim for each unlinked trainer.
        mark_reward_report_processed(
            connection,
            report_key=report_key,
            report_type="monthly",
            club_id=club_id,
        )
    return summary


def process_pending_monthly_economy_rewards(
    monthly_reports,
    club_id=1,
):
    if not monthly_reports:
        return []
    processed_keys = list_processed_reward_report_keys(club_id)
    summaries = []
    for month_key in sorted(monthly_reports):
        if f"monthly:{month_key}" in processed_keys:
            summaries.append(_monthly_summary(month_key, already_processed=True))
            continue
        summaries.append(
            process_monthly_report_economy(
                month_key=month_key,
                report=monthly_reports[month_key],
                club_id=club_id,
            )
        )
    return summaries
