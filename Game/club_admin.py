from datetime import datetime, timedelta, timezone

from .club_context import get_club_context_by_club_id, record_audit_event
from .database import database_connection, utc_now_string


INSTALLATION_STATUSES = {
    "pending",
    "active",
    "suspended",
    "ownership_review",
    "deletion_requested",
    "deleted",
}


def suspend_provider_archived_club(club_id, *, detected_at=None):
    """Suspend a provider-confirmed archived club without deleting its data."""
    club_id = int(club_id)
    now = detected_at or utc_now_string()
    context = get_club_context_by_club_id(club_id)
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT clubs.status AS club_status,
                   installations.installation_id,
                   installations.status AS installation_status
            FROM clubs
            LEFT JOIN guild_installations AS installations
              ON installations.club_id = clubs.club_id
            WHERE clubs.club_id = ?
            """,
            (club_id,),
        ).fetchone()
        if row is None:
            return False
        if row["club_status"] in {"deleted", "deletion_requested"}:
            return False
        changed = (
            row["club_status"] != "suspended"
            or row["installation_status"] not in {None, "suspended"}
        )
        connection.execute(
            """
            UPDATE clubs
            SET status = 'suspended', suspended_at = COALESCE(suspended_at, ?),
                updated_at = ?
            WHERE club_id = ?
            """,
            (now, now, club_id),
        )
        if row["installation_id"] is not None:
            connection.execute(
                """
                UPDATE guild_installations
                SET status = 'suspended', updated_at = ?
                WHERE installation_id = ?
                """,
                (now, int(row["installation_id"])),
            )
        if changed:
            record_audit_event(
                "provider_archived_club_suspended",
                context=context,
                actor_discord_id=None,
                target_type="club",
                target_id=club_id,
                details={
                    "reason": "uma.moe reported the club as archived",
                    "data_deleted": False,
                },
                connection=connection,
            )
    return changed


def claim_provider_archived_alert(
    context,
    recipient_discord_id,
    claim_token,
    *,
    now=None,
):
    """Claim one retryable DM after a provider archive suspension."""
    recipient_discord_id = str(recipient_discord_id)
    claim_token = str(claim_token)
    if not recipient_discord_id or not claim_token:
        return False
    current = now or datetime.now(timezone.utc)
    if isinstance(current, str):
        current = datetime.fromisoformat(current.replace("Z", "+00:00"))
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current_text = current.isoformat()
    stale_claim_cutoff = (current - timedelta(minutes=10)).isoformat()
    with database_connection() as connection:
        suspension = connection.execute(
            """
            SELECT 1 FROM club_audit_log
            WHERE club_id = ?
              AND event_type = 'provider_archived_club_suspended'
            LIMIT 1
            """,
            (context.club_id,),
        ).fetchone()
        if suspension is None:
            return False
        connection.execute(
            """
            INSERT OR IGNORE INTO club_provider_archive_notifications (
                club_id, recipient_discord_id, status, created_at, updated_at
            ) VALUES (?, ?, 'pending', ?, ?)
            """,
            (
                context.club_id,
                recipient_discord_id,
                current_text,
                current_text,
            ),
        )
        claimed = connection.execute(
            """
            UPDATE club_provider_archive_notifications
            SET status = 'claimed', claim_token = ?, claimed_at = ?,
                updated_at = ?, last_error = NULL
            WHERE club_id = ? AND recipient_discord_id = ?
              AND (
                    status IN ('pending', 'failed')
                    OR (status = 'claimed' AND claimed_at < ?)
              )
            """,
            (
                claim_token,
                current_text,
                current_text,
                context.club_id,
                recipient_discord_id,
                stale_claim_cutoff,
            ),
        )
    return claimed.rowcount == 1


def complete_provider_archived_alert(
    context,
    recipient_discord_id,
    claim_token,
    *,
    sent,
    error=None,
    now=None,
):
    """Complete a claimed archive DM, retaining failures for later retry."""
    recipient_discord_id = str(recipient_discord_id)
    claim_token = str(claim_token)
    current_value = now or utc_now_string()
    if isinstance(current_value, datetime):
        if current_value.tzinfo is None:
            current_value = current_value.replace(tzinfo=timezone.utc)
        current_text = current_value.isoformat()
    else:
        current_text = str(current_value)
    status = "sent" if sent else "failed"
    last_error = None if sent or error is None else str(error)[:1000]
    with database_connection() as connection:
        completed = connection.execute(
            """
            UPDATE club_provider_archive_notifications
            SET status = ?, claim_token = NULL, claimed_at = NULL,
                sent_at = CASE WHEN ? = 'sent' THEN ? ELSE sent_at END,
                last_error = ?, updated_at = ?
            WHERE club_id = ? AND recipient_discord_id = ?
              AND status = 'claimed' AND claim_token = ?
            """,
            (
                status,
                status,
                current_text,
                last_error,
                current_text,
                context.club_id,
                recipient_discord_id,
                claim_token,
            ),
        )
        if completed.rowcount != 1:
            return False
        if sent:
            record_audit_event(
                "provider_archived_club_alert_sent",
                context=context,
                actor_discord_id=None,
                target_type="discord_user",
                target_id=recipient_discord_id,
                details={"delivery": "private_dm"},
                connection=connection,
            )
    return True


def update_installation_configuration(
    context,
    actor_discord_id,
    *,
    officer_role_id,
    bot_channel_id,
    game_channel_id,
    weekly_channel_id,
    monthly_channel_id,
    member_status_channel_id,
    ura_league_channel_id,
    pass_quota,
    warning_quota,
):
    pass_quota = int(pass_quota)
    warning_quota = int(warning_quota)
    if pass_quota <= 0:
        raise ValueError("The pass quota must be greater than zero.")
    if warning_quota < 0 or warning_quota > pass_quota:
        raise ValueError("The warning quota cannot exceed the pass quota.")
    warning_zone_enabled = warning_quota < pass_quota
    stored_warning_quota = (
        warning_quota if warning_zone_enabled else max(0, pass_quota - 1)
    )

    values = {
        "officer_role_id": officer_role_id,
        "bot_channel_id": bot_channel_id,
        "game_channel_id": game_channel_id,
        "weekly_channel_id": weekly_channel_id,
        "monthly_channel_id": monthly_channel_id,
        "member_status_channel_id": member_status_channel_id,
        "ura_league_channel_id": ura_league_channel_id,
    }
    normalized = {
        key: None if value is None else str(value)
        for key, value in values.items()
    }
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE guild_installations
            SET officer_role_id = ?, bot_channel_id = ?, game_channel_id = ?,
                weekly_channel_id = ?,
                monthly_channel_id = ?, member_status_channel_id = ?,
                ura_league_channel_id = ?, pass_quota = ?, warning_quota = ?,
                warning_zone_enabled = ?, updated_at = ?
            WHERE installation_id = ? AND club_id = ?
            """,
            (
                normalized["officer_role_id"],
                normalized["bot_channel_id"],
                normalized["game_channel_id"],
                normalized["weekly_channel_id"],
                normalized["monthly_channel_id"],
                normalized["member_status_channel_id"],
                normalized["ura_league_channel_id"],
                pass_quota,
                stored_warning_quota,
                int(warning_zone_enabled),
                now,
                context.installation_id,
                context.club_id,
            ),
        )
        record_audit_event(
            "installation_configuration_changed",
            context=context,
            actor_discord_id=actor_discord_id,
            target_type="installation",
            target_id=context.installation_id,
            details={
                **normalized,
                "pass_quota": pass_quota,
                "warning_quota": warning_quota,
                "warning_zone_enabled": warning_zone_enabled,
            },
            connection=connection,
        )


def update_installation_quotas(
    context,
    actor_discord_id,
    *,
    pass_quota,
    warning_quota,
):
    """Update only an installation's active quota thresholds.

    This deliberately avoids rewriting channel and role bindings.  It is used
    for a live policy adjustment after a club has completed onboarding.
    """
    pass_quota = int(pass_quota)
    warning_quota = int(warning_quota)
    if pass_quota <= 0:
        raise ValueError("The pass quota must be greater than zero.")
    if warning_quota < 0 or warning_quota > pass_quota:
        raise ValueError("The warning quota cannot exceed the pass quota.")

    warning_zone_enabled = warning_quota < pass_quota
    stored_warning_quota = (
        warning_quota if warning_zone_enabled else max(0, pass_quota - 1)
    )
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE guild_installations
            SET pass_quota = ?, warning_quota = ?, warning_zone_enabled = ?,
                updated_at = ?
            WHERE installation_id = ? AND club_id = ?
            """,
            (
                pass_quota,
                stored_warning_quota,
                int(warning_zone_enabled),
                now,
                context.installation_id,
                context.club_id,
            ),
        )
        record_audit_event(
            "installation_quotas_changed",
            context=context,
            actor_discord_id=actor_discord_id,
            target_type="installation",
            target_id=context.installation_id,
            details={
                "pass_quota": pass_quota,
                "warning_quota": warning_quota,
                "warning_zone_enabled": warning_zone_enabled,
            },
            connection=connection,
        )


def set_installation_status(
    context,
    actor_discord_id,
    status,
    *,
    reason=None,
):
    status = str(status)
    if status not in INSTALLATION_STATUSES:
        raise ValueError("Unknown installation status.")
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE guild_installations
            SET status = ?, updated_at = ?
            WHERE installation_id = ? AND club_id = ?
            """,
            (status, now, context.installation_id, context.club_id),
        )
        record_audit_event(
            "installation_status_changed",
            context=context,
            actor_discord_id=actor_discord_id,
            target_type="installation",
            target_id=context.installation_id,
            details={"status": status, "reason": reason},
            connection=connection,
        )


def transfer_verified_club_owner(
    context,
    actor_discord_id,
    *,
    new_owner_discord_id,
    new_leader_viewer_id,
):
    """Reject legacy direct ownership transfers.

    Ownership changes must pass through ``ClubVerificationService`` so the
    current uma.moe leader and Discord identity are checked immediately before
    authority changes hands. Keeping this guard prevents older callers from
    bypassing the Phase 5 verification workflow.
    """
    del context, actor_discord_id, new_owner_discord_id, new_leader_viewer_id
    raise ValueError(
        "Club ownership must be transferred through the verified club "
        "application workflow."
    )
