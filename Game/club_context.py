import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import IntEnum

from .database import database_connection, utc_now_string
from app_core.time_utils import effective_data_date


ACTIVE_STATUS = "active"

INSTALLATION_CHANNEL_FIELDS = (
    "bot_channel_id",
    "game_channel_id",
    "weekly_channel_id",
    "monthly_channel_id",
    "member_status_channel_id",
    "ura_league_channel_id",
)

ACCESS_MESSAGES = {
    "unapproved": (
        "This Discord server is not approved to use Tazuna-bot club or game "
        "features."
    ),
    "pending": "This server's Tazuna-bot installation is awaiting verification.",
    "suspended": "This club's Tazuna-bot installation is currently suspended.",
    "ownership_review": (
        "This club's owner-only controls are unavailable while ownership is reviewed."
    ),
    "deletion_requested": (
        "This club is unavailable while its deletion request is reviewed."
    ),
    "deleted": "This club's Tazuna-bot installation has been deleted.",
    "wrong_club": (
        "Your linked game identity is not an active member of this server's club."
    ),
    "not_linked": "Your game account is not linked to a club identity.",
    "officer": "Only a configured club officer can use that feature.",
    "club_owner": "Only the verified club owner can use that feature.",
    "bot_owner": "Only the Tazuna-bot owner can use that feature.",
}


class ClubAccessError(ValueError):
    def __init__(self, code, message=None):
        self.code = str(code)
        self.message = str(message or ACCESS_MESSAGES.get(self.code, self.code))
        super().__init__(self.message)


class PermissionLevel(IntEnum):
    PUBLIC = 0
    MEMBER = 1
    OFFICER = 2
    CLUB_OWNER = 3
    BOT_OWNER = 4


@dataclass(frozen=True)
class ClubContext:
    club_id: int
    installation_id: int
    circle_id: str | None
    club_name: str
    club_status: str
    leader_viewer_id: str | None
    timezone_name: str
    guild_id: str
    installation_status: str
    verified_owner_discord_id: str | None
    officer_role_id: str | None
    member_role_id: str | None
    bot_channel_id: str | None
    game_channel_id: str | None
    weekly_channel_id: str | None
    monthly_channel_id: str | None
    member_status_channel_id: str | None
    ura_league_channel_id: str | None
    pass_quota: int
    warning_quota: int
    warning_zone_enabled: bool
    week5_quota_enabled: bool
    consecutive_strikes_to_flag: int
    overtime_week1_rank: int | None
    overtime_week2_rank: int | None
    overtime_week3_rank: int | None
    overtime_week4_rank: int | None
    overtime_week5_rank: int | None
    fans_coverage_enabled: bool

    @classmethod
    def from_row(cls, row):
        optional_fields = (
            "circle_id",
            "leader_viewer_id",
            "verified_owner_discord_id",
            "officer_role_id",
            "member_role_id",
            *INSTALLATION_CHANNEL_FIELDS,
        )
        values = {
            field: None if row[field] is None else str(row[field])
            for field in optional_fields
        }
        # This fallback protects an installation created before migration 21 if
        # its first read happens during a partial rollout. The migration itself
        # also persists this same value for every existing installation.
        if values["game_channel_id"] is None:
            values["game_channel_id"] = values["bot_channel_id"]
        return cls(
            club_id=int(row["club_id"]),
            installation_id=int(row["installation_id"]),
            club_name=str(row["club_name"]),
            club_status=str(row["club_status"]),
            timezone_name=str(row["timezone_name"]),
            guild_id=str(row["guild_id"]),
            installation_status=str(row["installation_status"]),
            pass_quota=int(row["pass_quota"]),
            warning_quota=int(row["warning_quota"]),
            warning_zone_enabled=bool(row["warning_zone_enabled"]),
            week5_quota_enabled=bool(row["week5_quota_enabled"]),
            consecutive_strikes_to_flag=int(row["consecutive_strikes_to_flag"]),
            overtime_week1_rank=(
                None
                if row["overtime_week1_rank"] is None
                else int(row["overtime_week1_rank"])
            ),
            overtime_week2_rank=(
                None
                if row["overtime_week2_rank"] is None
                else int(row["overtime_week2_rank"])
            ),
            overtime_week3_rank=(
                None
                if row["overtime_week3_rank"] is None
                else int(row["overtime_week3_rank"])
            ),
            overtime_week4_rank=(
                None
                if row["overtime_week4_rank"] is None
                else int(row["overtime_week4_rank"])
            ),
            overtime_week5_rank=(
                None
                if row["overtime_week5_rank"] is None
                else int(row["overtime_week5_rank"])
            ),
            fans_coverage_enabled=bool(row["fans_coverage_enabled"]),
            **values,
        )

    def channel_id(self, field_name):
        if field_name not in INSTALLATION_CHANNEL_FIELDS:
            raise ValueError(f"Unknown installation channel: {field_name}")
        return getattr(self, field_name)


CONTEXT_QUERY = """
    SELECT
        c.club_id,
        c.circle_id,
        c.club_name,
        c.status AS club_status,
        c.leader_viewer_id,
        c.timezone_name,
        gi.installation_id,
        gi.guild_id,
        gi.status AS installation_status,
        gi.verified_owner_discord_id,
        gi.officer_role_id,
        gi.member_role_id,
        gi.bot_channel_id,
        gi.game_channel_id,
        gi.weekly_channel_id,
        gi.monthly_channel_id,
        gi.member_status_channel_id,
        gi.ura_league_channel_id,
        gi.pass_quota,
        CASE
            WHEN gi.warning_zone_enabled = 0 THEN gi.pass_quota
            ELSE gi.warning_quota
        END AS warning_quota,
        gi.warning_zone_enabled,
        gi.week5_quota_enabled,
        gi.consecutive_strikes_to_flag,
        gi.overtime_week1_rank,
        gi.overtime_week2_rank,
        gi.overtime_week3_rank,
        gi.overtime_week4_rank,
        gi.overtime_week5_rank,
        gi.fans_coverage_enabled
    FROM guild_installations AS gi
    JOIN clubs AS c ON c.club_id = gi.club_id
"""


def _context_for_guild(connection, guild_id):
    row = connection.execute(
        CONTEXT_QUERY + " WHERE gi.guild_id = ?",
        (str(guild_id),),
    ).fetchone()
    return None if row is None else ClubContext.from_row(row)


def get_club_context(guild_id):
    if guild_id is None:
        return None
    with database_connection() as connection:
        return _context_for_guild(connection, guild_id)


def get_club_context_by_club_id(club_id):
    """Resolve the single approved Discord installation for a club."""
    with database_connection() as connection:
        row = connection.execute(
            CONTEXT_QUERY + " WHERE c.club_id = ?",
            (int(club_id),),
        ).fetchone()
    return None if row is None else ClubContext.from_row(row)


def list_club_contexts():
    with database_connection() as connection:
        rows = connection.execute(CONTEXT_QUERY + " ORDER BY c.club_id").fetchall()
    return [ClubContext.from_row(row) for row in rows]


def _status_error(context):
    for status in (context.installation_status, context.club_status):
        # A leader change must not erase or suspend ordinary club activity.
        # Ownership review only removes verified-owner authority until the new
        # leader completes verification.
        if status in {ACTIVE_STATUS, "ownership_review"}:
            continue
        if status == "migration_pending":
            return ClubAccessError("pending")
        return ClubAccessError(status if status in ACCESS_MESSAGES else "pending")
    return None


def require_active_club_context(guild_id):
    context = get_club_context(guild_id)
    if context is None:
        raise ClubAccessError("unapproved")
    error = _status_error(context)
    if error is not None:
        raise error
    return context


def get_linked_viewer_id(discord_user_id, connection=None):
    if connection is None:
        with database_connection() as connection:
            return get_linked_viewer_id(discord_user_id, connection=connection)
    row = connection.execute(
        """
        SELECT viewer_id
        FROM trainer_links
        WHERE user_id = ? AND unlinked_at IS NULL
        ORDER BY linked_at DESC
        LIMIT 1
        """,
        (int(discord_user_id),),
    ).fetchone()
    if row is not None:
        return str(row["viewer_id"])
    row = connection.execute(
        "SELECT club_viewer_id FROM players WHERE user_id = ?",
        (int(discord_user_id),),
    ).fetchone()
    if row is None or row["club_viewer_id"] is None:
        return None
    return str(row["club_viewer_id"])


def active_membership_for_viewer(club_id, viewer_id, connection=None):
    if viewer_id is None:
        return None
    if connection is None:
        with database_connection() as connection:
            return active_membership_for_viewer(
                club_id,
                viewer_id,
                connection=connection,
            )
    row = connection.execute(
        """
        SELECT membership_id, club_id, viewer_id, trainer_name,
               joined_at, last_synced_at
        FROM club_memberships
        WHERE club_id = ? AND viewer_id = ? AND left_at IS NULL
        ORDER BY joined_at DESC
        LIMIT 1
        """,
        (int(club_id), str(viewer_id)),
    ).fetchone()
    return None if row is None else dict(row)


def active_membership_for_user(context, discord_user_id):
    with database_connection() as connection:
        viewer_id = get_linked_viewer_id(discord_user_id, connection=connection)
        if viewer_id is None:
            return None
        return active_membership_for_viewer(
            context.club_id,
            viewer_id,
            connection=connection,
        )


def require_active_member(context, discord_user_id):
    with database_connection() as connection:
        viewer_id = get_linked_viewer_id(discord_user_id, connection=connection)
        if viewer_id is None:
            raise ClubAccessError("not_linked")
        membership = active_membership_for_viewer(
            context.club_id,
            viewer_id,
            connection=connection,
        )
    if membership is None:
        raise ClubAccessError("wrong_club")
    return membership


def active_context_for_user(discord_user_id):
    with database_connection() as connection:
        viewer_id = get_linked_viewer_id(discord_user_id, connection=connection)
        if viewer_id is None:
            return None
        row = connection.execute(
            CONTEXT_QUERY
            + """
              JOIN club_memberships AS cm ON cm.club_id = c.club_id
              WHERE cm.viewer_id = ? AND cm.left_at IS NULL
                AND c.status IN ('active', 'ownership_review')
                AND gi.status IN ('active', 'ownership_review')
              ORDER BY cm.joined_at DESC
              LIMIT 1
            """,
            (viewer_id,),
        ).fetchone()
    return None if row is None else ClubContext.from_row(row)


def reconcile_club_memberships(context, members, occurred_at=None):
    occurred_at = str(occurred_at or utc_now_string())
    current = {}
    for raw_viewer_id, member in (members or {}).items():
        if not isinstance(member, dict) or member.get("status") == "left":
            continue
        viewer_id = str(member.get("viewer_id") or raw_viewer_id)
        trainer_name = str(
            member.get("name") or member.get("trainer_name") or viewer_id
        )
        current[viewer_id] = trainer_name

    joined = 0
    rejoined = 0
    left = 0
    with database_connection() as connection:
        onboarding = connection.execute(
            """
            SELECT membership_baselined_at
            FROM club_onboarding_state
            WHERE club_id = ?
            """,
            (context.club_id,),
        ).fetchone()
        if onboarding is None or onboarding["membership_baselined_at"] is None:
            existing_count = connection.execute(
                """
                SELECT COUNT(*) AS total
                FROM club_memberships
                WHERE club_id = ?
                """,
                (context.club_id,),
            ).fetchone()["total"]
            if int(existing_count) == 0:
                # First successful roster sync: seed active membership rows
                # without emitting one fake join notification per veteran.
                for viewer_id, trainer_name in current.items():
                    other_membership = connection.execute(
                        """
                        SELECT membership_id, club_id, trainer_name
                        FROM club_memberships
                        WHERE viewer_id = ? AND club_id != ? AND left_at IS NULL
                        """,
                        (viewer_id, context.club_id),
                    ).fetchone()
                    if other_membership is not None:
                        connection.execute(
                            """
                            UPDATE club_memberships
                            SET left_at = ?, last_synced_at = ?
                            WHERE membership_id = ?
                            """,
                            (occurred_at, occurred_at, other_membership["membership_id"]),
                        )
                        connection.execute(
                            """
                            INSERT INTO club_membership_events (
                                club_id, viewer_id, event_type, trainer_name, occurred_at
                            ) VALUES (?, ?, 'left', ?, ?)
                            """,
                            (
                                int(other_membership["club_id"]),
                                viewer_id,
                                str(other_membership["trainer_name"]),
                                occurred_at,
                            ),
                        )
                    connection.execute(
                        """
                        INSERT INTO club_memberships (
                            club_id, viewer_id, trainer_name, joined_at, last_synced_at
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            context.club_id,
                            viewer_id,
                            trainer_name,
                            occurred_at,
                            occurred_at,
                        ),
                    )

            connection.execute(
                """
                INSERT INTO club_onboarding_state (
                    club_id, membership_baselined_at, membership_baseline_member_count
                ) VALUES (?, ?, ?)
                ON CONFLICT (club_id) DO UPDATE SET
                    membership_baselined_at = COALESCE(
                        club_onboarding_state.membership_baselined_at,
                        excluded.membership_baselined_at
                    ),
                    membership_baseline_member_count = CASE
                        WHEN club_onboarding_state.membership_baselined_at IS NULL
                        THEN excluded.membership_baseline_member_count
                        ELSE club_onboarding_state.membership_baseline_member_count
                    END
                """,
                (context.club_id, occurred_at, len(current)),
            )
            # Older builds had no baseline marker and could grant an automatic
            # new-member excuse to veteran roster rows. Repair only records
            # that are demonstrably ordinary joins, never rejoin events.
            if int(existing_count) > 0:
                current_month = effective_data_date().strftime("%Y-%m")
                state_rows = connection.execute(
                    """
                    SELECT viewer_id, payload_json
                    FROM club_member_state
                    WHERE club_id = ? AND membership_status = 'veteran'
                    """,
                    (context.club_id,),
                ).fetchall()
                for state_row in state_rows:
                    try:
                        payload = json.loads(state_row["payload_json"])
                    except (TypeError, ValueError):
                        continue
                    if not payload.get("new_member_auto_excuse"):
                        continue
                    if str(payload.get("join_date") or "") == current_month:
                        continue
                    rejoined_event = connection.execute(
                        """
                        SELECT 1
                        FROM club_membership_events
                        WHERE club_id = ? AND viewer_id = ? AND event_type = 'rejoined'
                        LIMIT 1
                        """,
                        (context.club_id, str(state_row["viewer_id"])),
                    ).fetchone()
                    if rejoined_event is not None:
                        continue
                    payload["excused"] = False
                    payload["new_member_auto_excuse"] = False
                    payload["new_member_excuse_until"] = None
                    payload["new_member_excuse_reason"] = None
                    note_lines = str(payload.get("officer_notes") or "").splitlines()
                    if note_lines and note_lines[0].startswith(
                        "Automatically excused for first quota week until "
                    ):
                        payload["officer_notes"] = "\n".join(note_lines[1:]).strip()
                    connection.execute(
                        """
                        UPDATE club_member_state
                        SET payload_json = ?, updated_at = ?
                        WHERE club_id = ? AND viewer_id = ?
                        """,
                        (
                            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                            occurred_at,
                            context.club_id,
                            str(state_row["viewer_id"]),
                        ),
                    )
            return {"joined": 0, "rejoined": 0, "left": 0}

        active_rows = connection.execute(
            """
            SELECT membership_id, viewer_id, trainer_name
            FROM club_memberships
            WHERE club_id = ? AND left_at IS NULL
            """,
            (context.club_id,),
        ).fetchall()
        active = {str(row["viewer_id"]): row for row in active_rows}

        for viewer_id, trainer_name in current.items():
            other_membership = connection.execute(
                """
                SELECT membership_id, club_id, trainer_name
                FROM club_memberships
                WHERE viewer_id = ? AND club_id != ? AND left_at IS NULL
                """,
                (viewer_id, context.club_id),
            ).fetchone()
            if other_membership is not None:
                connection.execute(
                    """
                    UPDATE club_memberships
                    SET left_at = ?, last_synced_at = ?
                    WHERE membership_id = ?
                    """,
                    (occurred_at, occurred_at, other_membership["membership_id"]),
                )
                connection.execute(
                    """
                    INSERT INTO club_membership_events (
                        club_id, viewer_id, event_type, trainer_name, occurred_at
                    ) VALUES (?, ?, 'left', ?, ?)
                    """,
                    (
                        int(other_membership["club_id"]),
                        viewer_id,
                        str(other_membership["trainer_name"]),
                        occurred_at,
                    ),
                )

            existing = active.get(viewer_id)
            if existing is not None:
                connection.execute(
                    """
                    UPDATE club_memberships
                    SET trainer_name = ?, last_synced_at = ?
                    WHERE membership_id = ?
                    """,
                    (trainer_name, occurred_at, existing["membership_id"]),
                )
                continue

            previous = connection.execute(
                """
                SELECT 1
                FROM club_memberships
                WHERE club_id = ? AND viewer_id = ?
                LIMIT 1
                """,
                (context.club_id, viewer_id),
            ).fetchone()
            event_type = "rejoined" if previous is not None else "joined"
            connection.execute(
                """
                INSERT INTO club_memberships (
                    club_id, viewer_id, trainer_name, joined_at, last_synced_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    context.club_id,
                    viewer_id,
                    trainer_name,
                    occurred_at,
                    occurred_at,
                ),
            )
            connection.execute(
                """
                INSERT INTO club_membership_events (
                    club_id, viewer_id, event_type, trainer_name, occurred_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    context.club_id,
                    viewer_id,
                    event_type,
                    trainer_name,
                    occurred_at,
                ),
            )
            if event_type == "rejoined":
                rejoined += 1
            else:
                joined += 1

        for viewer_id, existing in active.items():
            if viewer_id in current:
                continue
            connection.execute(
                """
                UPDATE club_memberships
                SET left_at = ?, last_synced_at = ?
                WHERE membership_id = ?
                """,
                (occurred_at, occurred_at, existing["membership_id"]),
            )
            connection.execute(
                """
                INSERT INTO club_membership_events (
                    club_id, viewer_id, event_type, trainer_name, occurred_at
                ) VALUES (?, ?, 'left', ?, ?)
                """,
                (
                    context.club_id,
                    viewer_id,
                    str(existing["trainer_name"]),
                    occurred_at,
                ),
            )
            left += 1
    return {"joined": joined, "rejoined": rejoined, "left": left}


def permission_level(
    context,
    discord_user_id,
    member_role_ids=(),
    guild_role_ids=(),
    bot_owner_id=0,
):
    user_id = str(discord_user_id)
    if bot_owner_id and int(discord_user_id) == int(bot_owner_id):
        return PermissionLevel.BOT_OWNER
    if (
        context.club_status != "ownership_review"
        and context.installation_status != "ownership_review"
        and context.verified_owner_discord_id == user_id
    ):
        return PermissionLevel.CLUB_OWNER

    configured_role = context.officer_role_id
    member_roles = {str(role_id) for role_id in member_role_ids}
    guild_roles = {str(role_id) for role_id in guild_role_ids}
    if (
        configured_role is not None
        and configured_role in guild_roles
        and configured_role in member_roles
    ):
        return PermissionLevel.OFFICER
    if active_membership_for_user(context, discord_user_id) is not None:
        return PermissionLevel.MEMBER
    return PermissionLevel.PUBLIC


def require_permission(
    context,
    discord_user_id,
    required_level,
    member_role_ids=(),
    guild_role_ids=(),
    bot_owner_id=0,
):
    required_level = PermissionLevel(required_level)
    actual = permission_level(
        context,
        discord_user_id,
        member_role_ids=member_role_ids,
        guild_role_ids=guild_role_ids,
        bot_owner_id=bot_owner_id,
    )
    if actual >= required_level:
        return actual
    error_codes = {
        PermissionLevel.MEMBER: "wrong_club",
        PermissionLevel.OFFICER: "officer",
        PermissionLevel.CLUB_OWNER: "club_owner",
        PermissionLevel.BOT_OWNER: "bot_owner",
    }
    raise ClubAccessError(error_codes[required_level])


def validate_installation_bindings(
    context,
    guild_id,
    role_guild_ids=None,
    channel_guild_ids=None,
):
    guild_id = str(guild_id)
    role_guild_ids = {
        str(role_id): str(bound_guild_id)
        for role_id, bound_guild_id in (role_guild_ids or {}).items()
    }
    channel_guild_ids = {
        str(channel_id): str(bound_guild_id)
        for channel_id, bound_guild_id in (channel_guild_ids or {}).items()
    }
    issues = []
    if context.guild_id != guild_id:
        issues.append("The installation is bound to a different Discord server.")
    if context.officer_role_id is not None:
        bound_guild = role_guild_ids.get(context.officer_role_id)
        if bound_guild != guild_id:
            issues.append("The configured officer role is missing or belongs elsewhere.")
    if context.member_role_id is not None:
        bound_guild = role_guild_ids.get(context.member_role_id)
        if bound_guild != guild_id:
            issues.append("The configured member role is missing or belongs elsewhere.")
    for field_name in INSTALLATION_CHANNEL_FIELDS:
        channel_id = context.channel_id(field_name)
        if channel_id is None:
            if field_name not in {
                "bot_channel_id",
                "game_channel_id",
                "ura_league_channel_id",
            }:
                issues.append(f"{field_name} is not configured.")
            continue
        if channel_guild_ids.get(channel_id) != guild_id:
            issues.append(f"{field_name} is missing or belongs to another server.")
    return issues


def record_audit_event(
    event_type,
    context=None,
    actor_discord_id=None,
    target_type=None,
    target_id=None,
    details=None,
    connection=None,
):
    if connection is None:
        with database_connection() as connection:
            return record_audit_event(
                event_type,
                context=context,
                actor_discord_id=actor_discord_id,
                target_type=target_type,
                target_id=target_id,
                details=details,
                connection=connection,
            )
    details_json = None
    if details is not None:
        details_json = json.dumps(details, ensure_ascii=False, sort_keys=True)
    connection.execute(
        """
        INSERT INTO club_audit_log (
            club_id, installation_id, actor_discord_id, event_type,
            target_type, target_id, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            None if context is None else context.club_id,
            None if context is None else context.installation_id,
            None if actor_discord_id is None else str(actor_discord_id),
            str(event_type),
            None if target_type is None else str(target_type),
            None if target_id is None else str(target_id),
            details_json,
            utc_now_string(),
        ),
    )


def manual_sync_request_health(now=None):
    """Count real officer-triggered ``!sync`` requests for operating clubs.

    Provider request telemetry is intentionally separate from this.  A single
    manual sync can make several uma.moe requests, and verification/profile
    work can make requests without any ``!sync`` command at all.  The audit
    log is the authoritative record of commands an officer actually invoked.
    """
    now = now or datetime.now(timezone.utc)
    minute_cutoff = (now - timedelta(minutes=1)).isoformat()
    day_cutoff = (now - timedelta(days=1)).isoformat()
    active_manual_sync_events = """
        FROM club_audit_log AS audit
        JOIN clubs AS club ON club.club_id = audit.club_id
        WHERE audit.event_type = 'manual_sync_requested'
          AND club.status IN ('active', 'ownership_review')
          AND EXISTS (
              SELECT 1
              FROM guild_installations AS installation
              WHERE installation.club_id = club.club_id
                AND installation.status IN ('active', 'ownership_review')
          )
    """
    with database_connection() as connection:
        minute_count = connection.execute(
            "SELECT COUNT(*) "
            + active_manual_sync_events
            + " AND audit.created_at >= ?",
            (minute_cutoff,),
        ).fetchone()[0]
        day_count = connection.execute(
            "SELECT COUNT(*) "
            + active_manual_sync_events
            + " AND audit.created_at >= ?",
            (day_cutoff,),
        ).fetchone()[0]
        unique_clubs = connection.execute(
            "SELECT COUNT(DISTINCT audit.club_id) "
            + active_manual_sync_events
            + " AND audit.created_at >= ?",
            (day_cutoff,),
        ).fetchone()[0]
    return {
        "requests_last_minute": int(minute_count),
        "requests_last_day": int(day_count),
        "unique_clubs_last_day": int(unique_clubs),
    }
