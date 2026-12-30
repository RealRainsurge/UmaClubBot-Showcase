"""Database-backed cache and refresh policy for uma.moe circle data."""

import asyncio
import json
import weakref
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .database import database_connection
from .uma_moe_client import UmaMoeRequestError


RANK_REFRESH_MINUTES = (
    (100, 5),
    (1000, 10),
    (5000, 20),
    (10000, 30),
)
DEFAULT_REFRESH_MINUTES = 30


def utc_now():
    return datetime.now(timezone.utc)


def parse_provider_datetime(value):
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def rank_refresh_minutes(rank):
    try:
        rank = int(rank)
    except (TypeError, ValueError):
        return DEFAULT_REFRESH_MINUTES
    for maximum, minutes in RANK_REFRESH_MINUTES:
        if rank <= maximum:
            return minutes
    return DEFAULT_REFRESH_MINUTES


def period_key(year, month):
    return f"{int(year):04d}-{int(month):02d}"


def _latest_roster_update(payload):
    values = []
    circle = payload.get("circle") if isinstance(payload, dict) else None
    if isinstance(circle, dict):
        parsed = parse_provider_datetime(circle.get("last_updated"))
        if parsed is not None:
            values.append(parsed)
    for member in payload.get("members", []) if isinstance(payload, dict) else []:
        if not isinstance(member, dict):
            continue
        parsed = parse_provider_datetime(member.get("last_updated"))
        if parsed is not None:
            values.append(parsed)
    return max(values) if values else None


def _provider_metadata(payload, fetched_at):
    circle = payload.get("circle") if isinstance(payload, dict) else None
    if not isinstance(circle, dict):
        circle = {}
    live_update = parse_provider_datetime(circle.get("last_live_update"))
    roster_update = _latest_roster_update(payload)
    live_age = None
    roster_age = None
    if live_update is not None:
        live_age = max(0.0, (fetched_at - live_update).total_seconds())
    if roster_update is not None:
        roster_age = max(0.0, (fetched_at - roster_update).total_seconds())
    rank = circle.get("live_rank", circle.get("monthly_rank"))
    return live_update, roster_update, live_age, roster_age, rank


@dataclass(frozen=True)
class CachedCircleData:
    payload: dict
    circle_id: str
    period_key: str
    fetched_at: datetime
    age_seconds: float
    response_status: int
    from_cache: bool
    stale: bool
    failure_count: int
    next_eligible_refresh_at: datetime
    last_error: str | None = None

    @property
    def age_text(self):
        seconds = max(0, int(self.age_seconds))
        if seconds < 60:
            return f"{seconds}s"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes}m"
        hours = minutes // 60
        remaining_minutes = minutes % 60
        if hours < 24:
            return f"{hours}h {remaining_minutes}m"
        return f"{hours // 24}d {hours % 24}h"


class UmaMoeCircleCache:
    def __init__(self, client, *, now=None):
        self.client = client
        self.now = now or utc_now
        self._refresh_locks = weakref.WeakValueDictionary()

    async def get_circle(
        self,
        circle_id,
        year,
        month,
        *,
        club_id=None,
        force=False,
        bypass_backoff=False,
        allow_stale=True,
    ):
        circle_id = str(circle_id)
        key = period_key(year, month)
        lock = self._refresh_locks.setdefault((circle_id, key), asyncio.Lock())
        async with lock:
            return await self._get_circle(
                circle_id,
                year,
                month,
                club_id=club_id,
                force=force,
                bypass_backoff=bypass_backoff,
                allow_stale=allow_stale,
            )

    async def _get_circle(
        self,
        circle_id,
        year,
        month,
        *,
        club_id,
        force,
        bypass_backoff,
        allow_stale,
    ):
        key = period_key(year, month)
        now = self.now()
        cached, backoff = await asyncio.to_thread(
            self._load_refresh_state, circle_id, key, now
        )
        if backoff is not None and not bypass_backoff:
            backoff_until = parse_provider_datetime(
                backoff["next_eligible_refresh_at"]
            ) or now
            if now < backoff_until:
                if cached is not None and allow_stale:
                    return self._result(
                        cached,
                        now,
                        from_cache=True,
                        stale=True,
                    )
                raise UmaMoeRequestError(
                    "uma.moe refresh is deferred by provider backoff.",
                    kind="refresh_backoff",
                    status=backoff["response_status"],
                    retry_after_seconds=max(
                        1.0,
                        (backoff_until - now).total_seconds(),
                    ),
                )
        if cached is not None:
            finalized = cached["finalized_at"] is not None
            eligible_at = parse_provider_datetime(
                cached["next_eligible_refresh_at"]
            ) or now
            if finalized and not force:
                return self._result(cached, now, from_cache=True, stale=False)
            if not bypass_backoff and now < eligible_at:
                is_stale = bool(cached["last_error_kind"])
                return self._result(
                    cached,
                    now,
                    from_cache=True,
                    stale=is_stale,
                )
            if not force and now < eligible_at:
                return self._result(cached, now, from_cache=True, stale=False)

        try:
            response = await self.client.fetch_circle(circle_id, year, month)
        except UmaMoeRequestError as error:
            await asyncio.to_thread(
                self._record_failure, circle_id, key, club_id, error, now
            )
            cached = await asyncio.to_thread(self._load, circle_id, key, now)
            if allow_stale and cached is not None:
                return self._result(cached, now, from_cache=True, stale=True)
            raise

        await asyncio.to_thread(
            self._store_success,
            circle_id,
            key,
            club_id,
            response.payload,
            response.status,
            response.fetched_at,
        )
        cached = await asyncio.to_thread(self._load, circle_id, key, self.now())
        return self._result(cached, self.now(), from_cache=False, stale=False)

    def _load_refresh_state(self, circle_id, key, now):
        return self._load(circle_id, key, now), self._load_backoff(circle_id, key)

    def mark_finalized(self, circle_id, year, month):
        key = period_key(year, month)
        now_text = self.now().isoformat()
        with database_connection() as connection:
            connection.execute(
                """
                UPDATE uma_moe_circle_cache
                SET finalized_at = COALESCE(finalized_at, ?)
                WHERE circle_id = ? AND period_key = ?
                """,
                (now_text, str(circle_id), key),
            )

    def _load(self, circle_id, key, now):
        with database_connection() as connection:
            row = connection.execute(
                """
                SELECT *
                FROM uma_moe_circle_cache
                WHERE circle_id = ? AND period_key = ?
                """,
                (str(circle_id), key),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        try:
            result["payload"] = json.loads(result["payload_json"])
        except (TypeError, json.JSONDecodeError):
            return None
        fetched_at = parse_provider_datetime(result["fetched_at"])
        if fetched_at is None:
            return None
        result["current_age_seconds"] = max(
            0.0,
            (now - fetched_at).total_seconds(),
        )
        return result

    def _result(self, row, now, *, from_cache, stale):
        fetched_at = parse_provider_datetime(row["fetched_at"])
        eligible_at = parse_provider_datetime(row["next_eligible_refresh_at"])
        return CachedCircleData(
            payload=row["payload"],
            circle_id=str(row["circle_id"]),
            period_key=str(row["period_key"]),
            fetched_at=fetched_at,
            age_seconds=max(0.0, (now - fetched_at).total_seconds()),
            response_status=int(row["response_status"]),
            from_cache=bool(from_cache),
            stale=bool(stale),
            failure_count=int(row["consecutive_failures"]),
            next_eligible_refresh_at=eligible_at,
            last_error=row["last_error"],
        )

    def _store_success(
        self,
        circle_id,
        key,
        club_id,
        payload,
        status,
        fetched_at,
    ):
        live_update, roster_update, live_age, roster_age, rank = _provider_metadata(
            payload,
            fetched_at,
        )
        refresh_minutes = rank_refresh_minutes(rank)
        next_refresh = fetched_at + timedelta(minutes=refresh_minutes)
        resolved_club_id = club_id or self._club_id_for_circle(circle_id)
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO uma_moe_circle_cache (
                    circle_id, period_key, club_id, payload_json,
                    provider_last_updated_at, provider_last_live_update_at,
                    fetched_at, live_data_age_seconds, roster_data_age_seconds,
                    response_status, consecutive_failures,
                    next_eligible_refresh_at, last_error_kind, last_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, NULL, NULL)
                ON CONFLICT(circle_id, period_key) DO UPDATE SET
                    club_id = COALESCE(excluded.club_id,
                                       uma_moe_circle_cache.club_id),
                    payload_json = excluded.payload_json,
                    provider_last_updated_at = excluded.provider_last_updated_at,
                    provider_last_live_update_at =
                        excluded.provider_last_live_update_at,
                    fetched_at = excluded.fetched_at,
                    live_data_age_seconds = excluded.live_data_age_seconds,
                    roster_data_age_seconds = excluded.roster_data_age_seconds,
                    response_status = excluded.response_status,
                    consecutive_failures = 0,
                    next_eligible_refresh_at = excluded.next_eligible_refresh_at,
                    last_error_kind = NULL,
                    last_error = NULL
                """,
                (
                    circle_id,
                    key,
                    resolved_club_id,
                    json.dumps(payload, separators=(",", ":"), sort_keys=True),
                    roster_update.isoformat() if roster_update else None,
                    live_update.isoformat() if live_update else None,
                    fetched_at.isoformat(),
                    live_age,
                    roster_age,
                    int(status),
                    next_refresh.isoformat(),
                ),
            )
            connection.execute(
                """
                DELETE FROM uma_moe_refresh_backoff
                WHERE circle_id = ? AND period_key = ?
                """,
                (circle_id, key),
            )
            if resolved_club_id is not None:
                self._update_sync_success(
                    connection,
                    resolved_club_id,
                    key,
                    roster_update,
                    status,
                    next_refresh,
                )

    def _record_failure(self, circle_id, key, club_id, error, now):
        resolved_club_id = club_id or self._club_id_for_circle(circle_id)
        delay_seconds = self._failure_delay_seconds(error)
        next_refresh = now + timedelta(seconds=delay_seconds)
        with database_connection() as connection:
            connection.execute(
                """
                UPDATE uma_moe_circle_cache
                SET consecutive_failures = consecutive_failures + 1,
                    response_status = COALESCE(?, response_status),
                    next_eligible_refresh_at = ?,
                    last_error_kind = ?,
                    last_error = ?
                WHERE circle_id = ? AND period_key = ?
                """,
                (
                    error.status,
                    next_refresh.isoformat(),
                    error.kind,
                    str(error),
                    circle_id,
                    key,
                ),
            )
            connection.execute(
                """
                INSERT INTO uma_moe_refresh_backoff (
                    circle_id, period_key, club_id, response_status,
                    consecutive_failures, next_eligible_refresh_at,
                    last_error_kind, last_error, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
                ON CONFLICT(circle_id, period_key) DO UPDATE SET
                    club_id = COALESCE(excluded.club_id,
                                       uma_moe_refresh_backoff.club_id),
                    response_status = excluded.response_status,
                    consecutive_failures =
                        uma_moe_refresh_backoff.consecutive_failures + 1,
                    next_eligible_refresh_at =
                        excluded.next_eligible_refresh_at,
                    last_error_kind = excluded.last_error_kind,
                    last_error = excluded.last_error,
                    updated_at = excluded.updated_at
                """,
                (
                    circle_id,
                    key,
                    resolved_club_id,
                    error.status,
                    next_refresh.isoformat(),
                    error.kind,
                    str(error),
                    now.isoformat(),
                ),
            )
            if resolved_club_id is not None:
                connection.execute(
                    """
                    INSERT INTO club_sync_state (
                        club_id, last_attempted_at, last_error,
                        consecutive_failures, current_period_key, updated_at,
                        last_response_status, next_eligible_refresh_at
                    ) VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                    ON CONFLICT(club_id) DO UPDATE SET
                        last_attempted_at = excluded.last_attempted_at,
                        last_error = excluded.last_error,
                        consecutive_failures =
                            club_sync_state.consecutive_failures + 1,
                        current_period_key = excluded.current_period_key,
                        updated_at = excluded.updated_at,
                        last_response_status = excluded.last_response_status,
                        next_eligible_refresh_at =
                            excluded.next_eligible_refresh_at
                    """,
                    (
                        int(resolved_club_id),
                        now.isoformat(),
                        str(error),
                        key,
                        now.isoformat(),
                        error.status,
                        next_refresh.isoformat(),
                    ),
                )

    def _load_backoff(self, circle_id, key):
        with database_connection() as connection:
            row = connection.execute(
                """
                SELECT *
                FROM uma_moe_refresh_backoff
                WHERE circle_id = ? AND period_key = ?
                """,
                (str(circle_id), key),
            ).fetchone()
        return None if row is None else dict(row)

    def _update_sync_success(
        self,
        connection,
        club_id,
        key,
        roster_update,
        status,
        next_refresh,
    ):
        now = self.now()
        connection.execute(
            """
            INSERT INTO club_sync_state (
                club_id, last_attempted_at, last_succeeded_at,
                last_source_updated_at, last_error, consecutive_failures,
                current_period_key, updated_at, last_response_status,
                next_eligible_refresh_at, last_cache_age_seconds
            ) VALUES (?, ?, ?, ?, NULL, 0, ?, ?, ?, ?, 0)
            ON CONFLICT(club_id) DO UPDATE SET
                last_attempted_at = excluded.last_attempted_at,
                last_succeeded_at = excluded.last_succeeded_at,
                last_source_updated_at = excluded.last_source_updated_at,
                last_error = NULL,
                consecutive_failures = 0,
                current_period_key = excluded.current_period_key,
                updated_at = excluded.updated_at,
                last_response_status = excluded.last_response_status,
                next_eligible_refresh_at = excluded.next_eligible_refresh_at,
                last_cache_age_seconds = 0
            """,
            (
                int(club_id),
                now.isoformat(),
                now.isoformat(),
                roster_update.isoformat() if roster_update else None,
                key,
                now.isoformat(),
                int(status),
                next_refresh.isoformat(),
            ),
        )

    def _club_id_for_circle(self, circle_id):
        with database_connection() as connection:
            row = connection.execute(
                "SELECT club_id FROM clubs WHERE circle_id = ?",
                (str(circle_id),),
            ).fetchone()
        return None if row is None else int(row["club_id"])

    def _failure_delay_seconds(self, error):
        if error.retry_after_seconds is not None:
            return max(1.0, float(error.retry_after_seconds))
        if error.kind in {"permanent_http", "invalid_json", "invalid_payload"}:
            return 3600.0
        if error.kind == "not_found":
            return 600.0
        return 300.0


def record_request_event(**event):
    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO uma_moe_request_events (
                circle_id, period_key, requested_at, completed_at,
                status_code, outcome, attempt_number, latency_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(event["circle_id"]),
                str(event["period_key"]),
                event["requested_at"].isoformat(),
                event["completed_at"].isoformat(),
                event["status_code"],
                str(event["outcome"]),
                int(event["attempt_number"]),
                float(event["latency_ms"]),
            ),
        )


def request_health(now=None):
    """Return provider traffic for clubs that are currently able to operate.

    ``uma_moe_request_events`` also records direct Trainer-profile lookups used
    during verification.  Those events use a ``profile:<viewer_id>`` metric key,
    not a club circle ID.  Counting the raw table therefore made a single-club
    deployment appear to contact every historical or verification profile as a
    separate club.  Join through the current active installation instead, so
    this operational metric reflects the clubs actually being synchronized.
    Ownership-review installations remain included because their ordinary club
    activity deliberately continues while only owner controls are paused.
    """
    now = now or utc_now()
    minute_cutoff = (now - timedelta(minutes=1)).isoformat()
    day_cutoff = (now - timedelta(days=1)).isoformat()
    active_club_events = """
        FROM uma_moe_request_events AS request_event
        JOIN clubs AS club ON club.circle_id = request_event.circle_id
        JOIN guild_installations AS installation
          ON installation.club_id = club.club_id
        WHERE club.status IN ('active', 'ownership_review')
          AND installation.status IN ('active', 'ownership_review')
    """
    with database_connection() as connection:
        minute_count = connection.execute(
            "SELECT COUNT(*) "
            + active_club_events
            + " AND request_event.requested_at >= ?",
            (minute_cutoff,),
        ).fetchone()[0]
        day_count = connection.execute(
            "SELECT COUNT(*) "
            + active_club_events
            + " AND request_event.requested_at >= ?",
            (day_cutoff,),
        ).fetchone()[0]
        unique_clubs = connection.execute(
            "SELECT COUNT(DISTINCT request_event.circle_id) "
            + active_club_events
            + " AND request_event.requested_at >= ?",
            (day_cutoff,),
        ).fetchone()[0]
    alerts = []
    if minute_count >= 60:
        alerts.append("circle traffic reached the 60 requests/minute threshold")
    if day_count >= 100000:
        alerts.append("traffic reached the 100,000 requests/day threshold")
    if unique_clubs >= 1000:
        alerts.append("service reached the 1,000-club coordination threshold")
    return {
        "requests_last_minute": int(minute_count),
        "requests_last_day": int(day_count),
        "unique_clubs_last_day": int(unique_clubs),
        "alerts": alerts,
    }
