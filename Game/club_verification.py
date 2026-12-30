"""Club application, owner verification, and ownership-review workflows."""

import asyncio
import re
import uuid
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .database import database_connection, utc_now_string
from .uma_moe_client import UmaMoeRequestError


GENERIC_INVALID_MESSAGE = (
    "That Club ID is invalid or is not available for verification."
)
BUSY_MESSAGE = "That club verification is already being processed."
RATE_LIMIT_MESSAGE = "Too many verification attempts were made. Try again later."
PROVIDER_ERROR_MESSAGE = (
    "The club leader could not be checked right now. Please try again later."
)
CLAIM_TTL_MINUTES = 5
NOTIFICATION_CLAIM_TTL_MINUTES = 10
ATTEMPT_WINDOW_MINUTES = 15
MAX_ATTEMPTS_PER_WINDOW = 5

# Umamusume rewrites ordinary punctuation and quotation marks in Comments.  The
# full-width form is therefore the canonical public format.  ASCII is retained
# solely for already-created applications and manual recovery.
COMMENT_PREFIX = r"UmaClubBot(?:\. Discord: |． Discord： )"
DISCORD_ID_COMMENT = re.compile(rf"^{COMMENT_PREFIX}([0-9]+)$")
DISCORD_USERNAME_COMMENT = re.compile(
    rf'^{COMMENT_PREFIX}(?:"([^"\r\n]+)"|”([^”\r\n]+)”)$'
)
FLAGGED_COMMENTS = {
    "UmaClubBot. Discord: FLAGGED",
    "UmaClubBot． Discord： FLAGGED",
}


class ClubVerificationError(ValueError):
    def __init__(self, code, message):
        self.code = str(code)
        self.message = str(message)
        super().__init__(self.message)


@dataclass(frozen=True)
class VerificationResult:
    outcome: str
    message: str
    application_id: int
    circle_id: str
    intended_guild_id: str
    applicant_discord_id: str
    applicant_username: str
    resolved_leader_viewer_id: str | None = None
    verification_method: str | None = None
    attempt_id: int | None = None
    notify_owner: bool = False


def utc_now():
    return datetime.now(timezone.utc)


def normalize_circle_id(value):
    normalized = str(value or "").strip()
    if not normalized.isdecimal() or not 1 <= len(normalized) <= 20:
        raise ClubVerificationError("invalid", GENERIC_INVALID_MESSAGE)
    if int(normalized) <= 0:
        raise ClubVerificationError("invalid", GENERIC_INVALID_MESSAGE)
    return normalized


def normalize_discord_id(value):
    normalized = str(value or "").strip()
    if not normalized.isdecimal() or not 1 <= len(normalized) <= 32:
        raise ValueError("Discord IDs must contain only decimal digits.")
    if int(normalized) <= 0:
        raise ValueError("Discord IDs must be positive.")
    return normalized


def parse_verification_comment(comment):
    """Return the verification method and value without retaining the Comment."""
    if not isinstance(comment, str):
        return None, None
    if comment in FLAGGED_COMMENTS:
        return "flagged", None
    match = DISCORD_ID_COMMENT.fullmatch(comment)
    if match is not None:
        return "discord_id", match.group(1)
    match = DISCORD_USERNAME_COMMENT.fullmatch(comment)
    if match is not None:
        return "discord_username", next(
            value for value in match.groups() if value is not None
        )
    return None, None


def _application_row(connection, circle_id):
    return connection.execute(
        """
        SELECT
            application.application_id,
            application.club_id,
            application.installation_id,
            application.circle_id,
            application.intended_guild_id,
            application.status,
            application.created_by_discord_id,
            application.created_at,
            application.updated_at,
            application.decided_at,
            club.club_name,
            club.status AS club_status,
            club.leader_viewer_id,
            installation.status AS installation_status,
            installation.verified_owner_discord_id,
            installation.officer_role_id,
            installation.bot_channel_id,
            installation.weekly_channel_id,
            installation.monthly_channel_id,
            installation.member_status_channel_id,
            installation.ura_league_channel_id
        FROM club_verification_applications AS application
        JOIN clubs AS club ON club.club_id = application.club_id
        JOIN guild_installations AS installation
          ON installation.installation_id = application.installation_id
        WHERE application.circle_id = ?
        """,
        (str(circle_id),),
    ).fetchone()


def get_verification_application(circle_id):
    try:
        circle_id = normalize_circle_id(circle_id)
    except ClubVerificationError:
        return None
    with database_connection() as connection:
        row = _application_row(connection, circle_id)
    return None if row is None else dict(row)


def list_verification_applications(status=None):
    query = """
        SELECT application.*, club.club_name
        FROM club_verification_applications AS application
        JOIN clubs AS club ON club.club_id = application.club_id
    """
    parameters = ()
    if status is not None:
        query += " WHERE application.status = ?"
        parameters = (str(status),)
    query += " ORDER BY application.application_id"
    with database_connection() as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]


def _audit(
    connection,
    application,
    event_type,
    *,
    actor_discord_id=None,
    target_type="club_application",
    target_id=None,
    details_json=None,
):
    connection.execute(
        """
        INSERT INTO club_audit_log (
            club_id, installation_id, actor_discord_id, event_type,
            target_type, target_id, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(application["club_id"]),
            int(application["installation_id"]),
            None if actor_discord_id is None else str(actor_discord_id),
            str(event_type),
            str(target_type),
            str(target_id or application["application_id"]),
            details_json,
            utc_now_string(),
        ),
    )


def create_pending_application(
    circle_id,
    intended_guild_id,
    created_by_discord_id,
    *,
    club_name=None,
    pass_quota=21_000_000,
    warning_quota=18_000_000,
):
    circle_id = normalize_circle_id(circle_id)
    intended_guild_id = normalize_discord_id(intended_guild_id)
    created_by_discord_id = normalize_discord_id(created_by_discord_id)
    pass_quota = int(pass_quota)
    warning_quota = int(warning_quota)
    if pass_quota <= 0 or warning_quota < 0 or warning_quota > pass_quota:
        raise ValueError("The warning quota cannot exceed the pass quota.")
    warning_zone_enabled = warning_quota < pass_quota
    stored_warning_quota = (
        warning_quota if warning_zone_enabled else max(0, pass_quota - 1)
    )
    now = utc_now_string()
    with database_connection() as connection:
        circle_conflict = connection.execute(
            "SELECT club_id, status FROM clubs WHERE circle_id = ?",
            (circle_id,),
        ).fetchone()
        guild_conflict = connection.execute(
            "SELECT club_id, status FROM guild_installations WHERE guild_id = ?",
            (intended_guild_id,),
        ).fetchone()
        if circle_conflict is not None or guild_conflict is not None:
            existing = _application_row(connection, circle_id)
            if (
                existing is not None
                and str(existing["intended_guild_id"]) == intended_guild_id
                and existing["status"] in {"pending", "flagged"}
            ):
                return dict(existing)
            raise ClubVerificationError("unavailable", GENERIC_INVALID_MESSAGE)

        club_id = connection.execute(
            """
            INSERT INTO clubs (
                circle_id, club_name, status, created_at, updated_at
            ) VALUES (?, ?, 'pending', ?, ?)
            """,
            (
                circle_id,
                str(club_name or f"Pending Club {circle_id}"),
                now,
                now,
            ),
        ).lastrowid
        installation_id = connection.execute(
            """
            INSERT INTO guild_installations (
                club_id, guild_id, pass_quota, warning_quota,
                warning_zone_enabled,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                club_id,
                intended_guild_id,
                pass_quota,
                stored_warning_quota,
                int(warning_zone_enabled),
                now,
                now,
            ),
        ).lastrowid
        application_id = connection.execute(
            """
            INSERT INTO club_verification_applications (
                club_id, installation_id, circle_id, intended_guild_id,
                status, created_by_discord_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)
            """,
            (
                club_id,
                installation_id,
                circle_id,
                intended_guild_id,
                created_by_discord_id,
                now,
                now,
            ),
        ).lastrowid
        application = _application_row(connection, circle_id)
        _audit(
            connection,
            application,
            "club_application_created",
            actor_discord_id=created_by_discord_id,
        )
    result = get_verification_application(circle_id)
    result["application_id"] = int(application_id)
    return result


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _acquire_claim(application_id, now, applicant_discord_id=None):
    claim_token = uuid.uuid4().hex
    expires_at = now + timedelta(minutes=CLAIM_TTL_MINUTES)
    with database_connection() as connection:
        connection.execute(
            "DELETE FROM club_verification_claims WHERE expires_at <= ?",
            (now.isoformat(),),
        )
        inserted = connection.execute(
            """
            INSERT OR IGNORE INTO club_verification_claims (
                application_id, claim_token, claimed_at, expires_at, applicant_discord_id
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                int(application_id),
                claim_token,
                now.isoformat(),
                expires_at.isoformat(),
                str(applicant_discord_id) if applicant_discord_id is not None else None,
            ),
        ).rowcount
    return claim_token if inserted else None


def _release_claim(application_id, claim_token):
    with database_connection() as connection:
        connection.execute(
            """
            DELETE FROM club_verification_claims
            WHERE application_id = ? AND claim_token = ?
            """,
            (int(application_id), str(claim_token)),
        )


def _rate_limited(application_id, applicant_discord_id, now):
    threshold = (now - timedelta(minutes=ATTEMPT_WINDOW_MINUTES)).isoformat()
    with database_connection() as connection:
        applicant_count = connection.execute(
            """
            SELECT COUNT(*) AS total
            FROM club_verification_attempts
            WHERE applicant_discord_id = ? AND attempted_at >= ? AND outcome != 'rate_limited'
            """,
            (str(applicant_discord_id), threshold),
        ).fetchone()["total"]
        circle_count = connection.execute(
            """
            SELECT COUNT(*) AS total
            FROM club_verification_attempts
            WHERE application_id = ? AND attempted_at >= ? AND outcome != 'rate_limited'
            """,
            (int(application_id), threshold),
        ).fetchone()["total"]
    return (
        int(applicant_count) >= MAX_ATTEMPTS_PER_WINDOW
        or int(circle_count) >= MAX_ATTEMPTS_PER_WINDOW
    )


def _record_attempt(
    application_id,
    applicant_discord_id,
    applicant_username,
    outcome,
    now,
    *,
    resolved_leader_viewer_id=None,
    verification_method=None,
    provider_fetched_at=None,
    owner_dm_status=None,
    failure_code=None,
    connection=None,
):
    with (database_connection() if connection is None else nullcontext(connection)) as connection:
        return connection.execute(
            """
            INSERT INTO club_verification_attempts (
                application_id, applicant_discord_id, applicant_username,
                resolved_leader_viewer_id, verification_method, outcome,
                provider_fetched_at, attempted_at, owner_dm_status,
                failure_code
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(application_id),
                str(applicant_discord_id),
                str(applicant_username),
                (
                    None
                    if resolved_leader_viewer_id is None
                    else str(resolved_leader_viewer_id)
                ),
                verification_method,
                str(outcome),
                provider_fetched_at,
                now.isoformat(),
                owner_dm_status,
                failure_code,
            ),
        ).lastrowid


def _circle_details(payload, requested_circle_id):
    circle = payload.get("circle") if isinstance(payload, dict) else None
    if not isinstance(circle, dict):
        raise ValueError("missing_circle")
    returned_id = circle.get("circle_id")
    if returned_id is not None and str(returned_id) != str(requested_circle_id):
        raise ValueError("wrong_circle")
    leader_viewer_id = circle.get("leader_viewer_id")
    if leader_viewer_id in (None, ""):
        raise ValueError("missing_leader")
    club_name = str(circle.get("name") or f"Club {requested_circle_id}")
    return str(leader_viewer_id), club_name


def _profile_comment(payload):
    if not isinstance(payload, dict):
        return None
    trainer = payload.get("trainer")
    if isinstance(trainer, dict):
        return trainer.get("comment")
    return payload.get("comment")


def _response_fetched_at(*responses):
    fetched = [
        response.fetched_at
        for response in responses
        if getattr(response, "fetched_at", None) is not None
    ]
    return max(fetched).isoformat() if fetched else None


def _approve_application(
    circle_id,
    applicant_discord_id,
    leader_viewer_id,
    club_name,
    *,
    actor_discord_id=None,
    now=None,
    expected_status=None,
    claim_token=None,
    decision_attempt_id=None,
):
    now = now or utc_now()
    now_text = now.isoformat()
    with database_connection() as connection:
        application = _application_row(connection, circle_id)
        if application is None or application["status"] not in {
            "pending",
            "ownership_review",
            "flagged",
        }:
            raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)
        if expected_status is not None and application["status"] != expected_status:
            raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)
        ownership_transfer = (
            application["status"] == "ownership_review"
            or application["club_status"] == "ownership_review"
        )
        conflicting_circle = connection.execute(
            """
            SELECT club_id FROM clubs
            WHERE circle_id = ? AND club_id != ? AND status != 'deleted'
            """,
            (str(circle_id), int(application["club_id"])),
        ).fetchone()
        conflicting_guild = connection.execute(
            """
            SELECT installation_id FROM guild_installations
            WHERE guild_id = ? AND installation_id != ? AND status != 'deleted'
            """,
            (
                str(application["intended_guild_id"]),
                int(application["installation_id"]),
            ),
        ).fetchone()
        if conflicting_circle is not None or conflicting_guild is not None:
            raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)

        query = (
            "UPDATE club_verification_applications SET status='verified', updated_at=?, decided_at=? "
            "WHERE application_id=? AND status=?"
        )
        params = (now_text, now_text, int(application["application_id"]), application["status"])
        if claim_token is not None:
            query += (" AND EXISTS (SELECT 1 FROM club_verification_claims "
                      "WHERE application_id=? AND claim_token=? AND expires_at>?)")
            params += (int(application["application_id"]), claim_token, now_text)
        decided = connection.execute(query, params)
        if decided.rowcount != 1:
            raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)
        connection.execute(
            """
            UPDATE clubs
            SET club_name = ?, leader_viewer_id = ?, status = 'active',
                verified_at = ?, updated_at = ?
            WHERE club_id = ?
            """,
            (
                str(club_name),
                str(leader_viewer_id),
                now_text,
                now_text,
                int(application["club_id"]),
            ),
        )
        installation_status = "active" if ownership_transfer else "pending"
        connection.execute(
            """
            UPDATE guild_installations
            SET verified_owner_discord_id = ?, status = ?,
                verified_at = ?, updated_at = ?
            WHERE installation_id = ?
            """,
            (
                str(applicant_discord_id),
                installation_status,
                now_text,
                now_text,
                int(application["installation_id"]),
            ),
        )
        connection.execute(
            """
            UPDATE club_ownership_reviews
            SET status = 'verified', resolved_at = ?,
                resolved_by_discord_id = ?
            WHERE club_id = ? AND status = 'pending'
            """,
            (
                now_text,
                str(actor_discord_id or applicant_discord_id),
                int(application["club_id"]),
            ),
        )
        if decision_attempt_id is not None:
            connection.execute(
                "UPDATE club_verification_attempts SET decision_at=?, decided_by_discord_id=? "
                "WHERE attempt_id=? AND application_id=? AND outcome='flagged'",
                (now_text, str(actor_discord_id), int(decision_attempt_id),
                 int(application["application_id"])),
            )
        _audit(
            connection,
            application,
            (
                "verified_club_owner_transferred"
                if ownership_transfer
                else "club_owner_verified"
            ),
            actor_discord_id=actor_discord_id or applicant_discord_id,
            target_type="discord_user",
            target_id=applicant_discord_id,
        )
    return get_verification_application(circle_id)


def _flag_application(circle_id, application, club_name, applicant_discord_id, now, *,
                      applicant_username, leader_viewer_id, fetched_at, claim_token):
    with database_connection() as connection:
        current = _application_row(connection, circle_id)
        if current is None or current["status"] not in {
            "pending",
            "ownership_review",
        }:
            raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)
        if current["status"] != application["status"]:
            raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)
        flagged = connection.execute(
            """
            UPDATE club_verification_applications
            SET status = 'flagged', updated_at = ?
            WHERE application_id = ? AND status = ?
              AND EXISTS (SELECT 1 FROM club_verification_claims
                          WHERE application_id=? AND claim_token=? AND expires_at>?)
            """,
            (now.isoformat(), int(application["application_id"]), application["status"],
             int(application["application_id"]), claim_token, now.isoformat()),
        )
        if flagged.rowcount != 1:
            raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)
        connection.execute(
            """
            UPDATE clubs SET club_name = ?, updated_at = ?
            WHERE club_id = ?
            """,
            (
                str(club_name),
                now.isoformat(),
                int(application["club_id"]),
            ),
        )
        _audit(
            connection,
            current,
            "club_verification_flagged",
            actor_discord_id=applicant_discord_id,
        )
        return _record_attempt(
            application["application_id"], applicant_discord_id, applicant_username,
            "flagged", now, resolved_leader_viewer_id=leader_viewer_id,
            verification_method="flagged", provider_fetched_at=fetched_at,
            owner_dm_status="pending", connection=connection,
        )


async def _run_db(func, *args, **kwargs):
    """Wait for DB work to finish on cancellation before releasing any claim."""
    task = asyncio.create_task(asyncio.to_thread(func, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def _acquire_claim_async(application_id, now, applicant_discord_id=None):
    # If cancelled while the worker obtains a claim, release the returned token.
    task = asyncio.create_task(asyncio.to_thread(_acquire_claim, application_id, now, applicant_discord_id))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        token = await task
        if token:
            await _run_db(_release_claim, application_id, token)
        raise


class ClubVerificationService:
    def __init__(self, provider, *, now=None):
        self.provider = provider
        self.now = now or utc_now

    async def verify(
        self,
        circle_id,
        applicant_discord_id,
        applicant_username,
        *,
        guild_available,
    ):
        circle_id = normalize_circle_id(circle_id)
        applicant_discord_id = normalize_discord_id(applicant_discord_id)
        applicant_username = str(applicant_username)
        application = await _run_db(get_verification_application, circle_id)
        if application is None or application["status"] not in {
            "pending",
            "flagged",
            "ownership_review",
        }:
            raise ClubVerificationError("invalid", GENERIC_INVALID_MESSAGE)
        if application["status"] == "flagged":
            return VerificationResult(
                outcome="flagged",
                message=(
                    "This application is awaiting manual verification by the "
                    "Tazuna-bot owner."
                ),
                application_id=int(application["application_id"]),
                circle_id=circle_id,
                intended_guild_id=str(application["intended_guild_id"]),
                applicant_discord_id=applicant_discord_id,
                applicant_username=applicant_username,
                resolved_leader_viewer_id=application["leader_viewer_id"],
                verification_method="flagged",
                notify_owner=False,
            )

        now = self.now()
        claim_token = await _acquire_claim_async(application["application_id"], now, applicant_discord_id)
        if claim_token is None:
            raise ClubVerificationError("busy", BUSY_MESSAGE)

        try:
            if await _run_db(_rate_limited, application["application_id"], applicant_discord_id, now):
                await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "rate_limited",
                    now,
                    failure_code="attempt_window",
                )
                raise ClubVerificationError("rate_limited", RATE_LIMIT_MESSAGE)
            if not guild_available:
                attempt_id = await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "guild_unavailable",
                    now,
                    failure_code="bot_not_in_intended_guild",
                )
                raise ClubVerificationError(
                    "guild_unavailable",
                    "Tazuna-bot is not available in the intended Discord server.",
                )

            try:
                first_circle = await self.provider.fetch_circle(
                    circle_id,
                    now.year,
                    now.month,
                )
                leader_viewer_id, club_name = _circle_details(
                    first_circle.payload,
                    circle_id,
                )
                profile = await self.provider.fetch_profile(leader_viewer_id)
                second_circle = await self.provider.fetch_circle(
                    circle_id,
                    now.year,
                    now.month,
                )
                confirmed_leader, confirmed_name = _circle_details(
                    second_circle.payload,
                    circle_id,
                )
            except (UmaMoeRequestError, ValueError):
                await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "provider_error",
                    now,
                    failure_code="fresh_provider_check_failed",
                )
                raise ClubVerificationError(
                    "provider_error",
                    PROVIDER_ERROR_MESSAGE,
                )

            fetched_at = _response_fetched_at(first_circle, profile, second_circle)
            if confirmed_leader != leader_viewer_id:
                await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "stale_application",
                    now,
                    resolved_leader_viewer_id=confirmed_leader,
                    provider_fetched_at=fetched_at,
                    failure_code="leader_changed_during_verification",
                )
                raise ClubVerificationError(
                    "stale",
                    "The club leader changed during verification. Please try again.",
                )
            method, value = parse_verification_comment(
                _profile_comment(profile.payload)
            )
            if method is None:
                attempt_id = await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "invalid_comment",
                    now,
                    resolved_leader_viewer_id=leader_viewer_id,
                    provider_fetched_at=fetched_at,
                    failure_code="comment_format",
                )
                return VerificationResult(
                    outcome="invalid_comment",
                    message=(
                        "The club leader's Comment does not use a supported "
                        "Tazuna-bot verification format."
                    ),
                    application_id=int(application["application_id"]),
                    circle_id=circle_id,
                    intended_guild_id=str(application["intended_guild_id"]),
                    applicant_discord_id=applicant_discord_id,
                    applicant_username=applicant_username,
                    resolved_leader_viewer_id=leader_viewer_id,
                    attempt_id=int(attempt_id),
                )

            if method == "discord_id" and value != applicant_discord_id:
                attempt_id = await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "identity_mismatch",
                    now,
                    resolved_leader_viewer_id=leader_viewer_id,
                    verification_method=method,
                    provider_fetched_at=fetched_at,
                    failure_code="discord_id_mismatch",
                )
                return VerificationResult(
                    outcome="identity_mismatch",
                    message=(
                        "The Discord ID in the club leader's Comment does not "
                        "match your account."
                    ),
                    application_id=int(application["application_id"]),
                    circle_id=circle_id,
                    intended_guild_id=str(application["intended_guild_id"]),
                    applicant_discord_id=applicant_discord_id,
                    applicant_username=applicant_username,
                    resolved_leader_viewer_id=leader_viewer_id,
                    verification_method=method,
                    attempt_id=int(attempt_id),
                )
            if method == "discord_username" and value != applicant_username:
                attempt_id = await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "identity_mismatch",
                    now,
                    resolved_leader_viewer_id=leader_viewer_id,
                    verification_method=method,
                    provider_fetched_at=fetched_at,
                    failure_code="discord_username_mismatch",
                )
                return VerificationResult(
                    outcome="identity_mismatch",
                    message=(
                        "The Discord username in the club leader's Comment does "
                        "not match your account."
                    ),
                    application_id=int(application["application_id"]),
                    circle_id=circle_id,
                    intended_guild_id=str(application["intended_guild_id"]),
                    applicant_discord_id=applicant_discord_id,
                    applicant_username=applicant_username,
                    resolved_leader_viewer_id=leader_viewer_id,
                    verification_method=method,
                    attempt_id=int(attempt_id),
                )

            if method == "flagged":
                attempt_id = await _run_db(
                    _flag_application, circle_id, application,
                    confirmed_name or club_name, applicant_discord_id, self.now(),
                    applicant_username=applicant_username,
                    leader_viewer_id=leader_viewer_id, fetched_at=fetched_at,
                    claim_token=claim_token,
                )
                return VerificationResult(
                    outcome="flagged",
                    message=(
                        "Your application was sent to the Tazuna-bot owner for "
                        "manual verification."
                    ),
                    application_id=int(application["application_id"]),
                    circle_id=circle_id,
                    intended_guild_id=str(application["intended_guild_id"]),
                    applicant_discord_id=applicant_discord_id,
                    applicant_username=applicant_username,
                    resolved_leader_viewer_id=leader_viewer_id,
                    verification_method=method,
                    attempt_id=int(attempt_id),
                    notify_owner=True,
                )

            try:
                await _run_db(_approve_application,
                    circle_id,
                    applicant_discord_id,
                    leader_viewer_id,
                    confirmed_name or club_name,
                    now=self.now(), expected_status=application["status"],
                    claim_token=claim_token,
                )
            except ClubVerificationError:
                await _run_db(_record_attempt,
                    application["application_id"],
                    applicant_discord_id,
                    applicant_username,
                    "stale_application",
                    now,
                    resolved_leader_viewer_id=leader_viewer_id,
                    verification_method=method,
                    provider_fetched_at=fetched_at,
                    failure_code="final_binding_check",
                )
                raise
            attempt_id = await _run_db(_record_attempt,
                application["application_id"],
                applicant_discord_id,
                applicant_username,
                "verified",
                now,
                resolved_leader_viewer_id=leader_viewer_id,
                verification_method=method,
                provider_fetched_at=fetched_at,
                owner_dm_status="not_required",
            )
            return VerificationResult(
                outcome="verified",
                message=(
                    "Club ownership was verified. The installation can now be "
                    "configured by its verified owner."
                ),
                application_id=int(application["application_id"]),
                circle_id=circle_id,
                intended_guild_id=str(application["intended_guild_id"]),
                applicant_discord_id=applicant_discord_id,
                applicant_username=applicant_username,
                resolved_leader_viewer_id=leader_viewer_id,
                verification_method=method,
                attempt_id=int(attempt_id),
            )
        finally:
            await _run_db(_release_claim, application["application_id"], claim_token)


def set_flagged_dm_status(attempt_id, status):
    status = str(status)
    if status not in {"sent", "failed"}:
        raise ValueError("Unknown owner DM delivery status.")
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE club_verification_attempts
            SET owner_dm_status = ?
            WHERE attempt_id = ? AND outcome = 'flagged'
            """,
            (status, int(attempt_id)),
        )


def decide_flagged_application(
    circle_id,
    bot_owner_discord_id,
    *,
    approve,
):
    circle_id = normalize_circle_id(circle_id)
    bot_owner_discord_id = normalize_discord_id(bot_owner_discord_id)
    now = utc_now()
    application = get_verification_application(circle_id)
    if application is None or application["status"] != "flagged":
        raise ClubVerificationError("invalid", GENERIC_INVALID_MESSAGE)
    with database_connection() as connection:
        attempt = connection.execute(
            """
            SELECT * FROM club_verification_attempts
            WHERE application_id = ? AND outcome = 'flagged'
            ORDER BY attempt_id DESC LIMIT 1
            """,
            (int(application["application_id"]),),
        ).fetchone()
    if attempt is None:
        raise ClubVerificationError("invalid", GENERIC_INVALID_MESSAGE)

    if approve:
        _approve_application(
            circle_id,
            attempt["applicant_discord_id"],
            attempt["resolved_leader_viewer_id"],
            application["club_name"],
            actor_discord_id=bot_owner_discord_id,
            now=now, expected_status="flagged", decision_attempt_id=attempt["attempt_id"],
        )
        decision = "approved"
    else:
        with database_connection() as connection:
            current = _application_row(connection, circle_id)
            decided = connection.execute(
                """
                UPDATE club_verification_applications
                SET status = 'rejected', updated_at = ?, decided_at = ?
                WHERE application_id = ? AND status = 'flagged'
                """,
                (now.isoformat(), now.isoformat(), int(application["application_id"])),
            )
            if decided.rowcount != 1:
                raise ClubVerificationError("stale", GENERIC_INVALID_MESSAGE)
            _audit(
                connection,
                current,
                "club_verification_rejected",
                actor_discord_id=bot_owner_discord_id,
            )
            connection.execute(
                "UPDATE club_verification_attempts SET decision_at=?, decided_by_discord_id=? "
                "WHERE attempt_id=? AND application_id=? AND outcome='flagged'",
                (now.isoformat(), bot_owner_discord_id, int(attempt["attempt_id"]),
                 int(application["application_id"])),
            )
        decision = "rejected"
    return {
        "decision": decision,
        "circle_id": circle_id,
        "applicant_discord_id": str(attempt["applicant_discord_id"]),
    }


def detect_leader_change(club_id, detected_leader_viewer_id, *, detected_at=None):
    detected_leader_viewer_id = str(detected_leader_viewer_id or "").strip()
    if not detected_leader_viewer_id:
        return False
    detected_at = str(detected_at or utc_now_string())
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT c.club_id, c.leader_viewer_id, c.status AS club_status,
                   gi.installation_id, gi.status AS installation_status
            FROM clubs AS c
            JOIN guild_installations AS gi ON gi.club_id = c.club_id
            WHERE c.club_id = ?
            """,
            (int(club_id),),
        ).fetchone()
        if row is None:
            return False
        previous = row["leader_viewer_id"]
        if previous is None or str(previous) == detected_leader_viewer_id:
            return False
        pending = connection.execute(
            """
            SELECT review_id, detected_leader_viewer_id
            FROM club_ownership_reviews
            WHERE club_id = ? AND status = 'pending'
            """,
            (int(club_id),),
        ).fetchone()
        if pending is not None:
            if str(pending["detected_leader_viewer_id"]) == detected_leader_viewer_id:
                return False
            connection.execute(
                """
                UPDATE club_ownership_reviews
                SET detected_leader_viewer_id = ?, detected_at = ?,
                    notification_claim_token = NULL,
                    notification_claimed_at = NULL,
                    owner_notified_at = NULL,
                    bot_owner_notified_at = NULL
                WHERE review_id = ?
                """,
                (detected_leader_viewer_id, detected_at, int(pending["review_id"])),
            )
            application = connection.execute(
                "SELECT * FROM club_verification_applications WHERE club_id = ?",
                (int(club_id),),
            ).fetchone()
            if application is not None:
                _audit(
                    connection,
                    application,
                    "club_ownership_review_leader_changed",
                    target_type="leader_viewer_id",
                    target_id=detected_leader_viewer_id,
                )
            return True
        connection.execute(
            """
            INSERT INTO club_ownership_reviews (
                club_id, installation_id, previous_leader_viewer_id,
                detected_leader_viewer_id, status, detected_at
            ) VALUES (?, ?, ?, ?, 'pending', ?)
            """,
            (
                int(club_id),
                int(row["installation_id"]),
                None if previous is None else str(previous),
                detected_leader_viewer_id,
                detected_at,
            ),
        )
        connection.execute(
            "UPDATE clubs SET status = 'ownership_review', updated_at = ? WHERE club_id = ?",
            (detected_at, int(club_id)),
        )
        connection.execute(
            """
            UPDATE guild_installations
            SET status = 'ownership_review', updated_at = ?
            WHERE installation_id = ?
            """,
            (detected_at, int(row["installation_id"])),
        )
        application = connection.execute(
            """
            SELECT * FROM club_verification_applications WHERE club_id = ?
            """,
            (int(club_id),),
        ).fetchone()
        if application is not None:
            connection.execute(
                """
                UPDATE club_verification_applications
                SET status = 'ownership_review', updated_at = ?, decided_at = NULL
                WHERE application_id = ?
                """,
                (detected_at, int(application["application_id"])),
            )
            _audit(
                connection,
                application,
                "club_ownership_review_started",
                target_type="leader_viewer_id",
                target_id=detected_leader_viewer_id,
            )
    return True


def claim_pending_ownership_review_notifications(*, limit=25, now=None):
    """Atomically claim undelivered leader-change alerts for Discord delivery."""
    now = now or utc_now()
    stale_before = now - timedelta(minutes=NOTIFICATION_CLAIM_TTL_MINUTES)
    token = uuid.uuid4().hex
    with database_connection() as connection:
        candidates = connection.execute(
            """
            SELECT review.review_id
            FROM club_ownership_reviews AS review
            WHERE review.status = 'pending'
              AND (
                    review.owner_notified_at IS NULL
                 OR review.bot_owner_notified_at IS NULL
              )
              AND (
                    review.notification_claim_token IS NULL
                 OR review.notification_claimed_at <= ?
              )
            ORDER BY review.detected_at, review.review_id
            LIMIT ?
            """,
            (stale_before.isoformat(), int(limit)),
        ).fetchall()
        review_ids = [int(row["review_id"]) for row in candidates]
        if not review_ids:
            return []
        placeholders = ",".join("?" for _ in review_ids)
        connection.execute(
            f"""
            UPDATE club_ownership_reviews
            SET notification_claim_token = ?, notification_claimed_at = ?
            WHERE review_id IN ({placeholders})
            """,
            (token, now.isoformat(), *review_ids),
        )
        rows = connection.execute(
            f"""
            SELECT review.*, club.circle_id, club.club_name,
                   installation.guild_id,
                   installation.verified_owner_discord_id
            FROM club_ownership_reviews AS review
            JOIN clubs AS club ON club.club_id = review.club_id
            JOIN guild_installations AS installation
              ON installation.installation_id = review.installation_id
            WHERE review.review_id IN ({placeholders})
              AND review.notification_claim_token = ?
            ORDER BY review.detected_at, review.review_id
            """,
            (*review_ids, token),
        ).fetchall()
    return [dict(row) for row in rows]


def complete_ownership_review_notification(
    review_id,
    claim_token,
    *,
    owner_sent=False,
    bot_owner_sent=False,
):
    """Record successful private alerts and release the delivery claim."""
    now = utc_now_string()
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT * FROM club_ownership_reviews
            WHERE review_id = ? AND notification_claim_token = ?
            """,
            (int(review_id), str(claim_token)),
        ).fetchone()
        if row is None:
            return False
        owner_notified_at = row["owner_notified_at"]
        bot_owner_notified_at = row["bot_owner_notified_at"]
        if owner_sent:
            owner_notified_at = now
        if bot_owner_sent:
            bot_owner_notified_at = now
        connection.execute(
            """
            UPDATE club_ownership_reviews
            SET owner_notified_at = ?, bot_owner_notified_at = ?,
                notification_claim_token = NULL,
                notification_claimed_at = NULL
            WHERE review_id = ? AND notification_claim_token = ?
            """,
            (
                owner_notified_at,
                bot_owner_notified_at,
                int(review_id),
                str(claim_token),
            ),
        )
    return True
