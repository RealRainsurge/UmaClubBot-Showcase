"""Transactional, club-scoped storage for synchronized club state."""

import copy
import json
import uuid
from datetime import datetime, timedelta, timezone

from . import database
from .database import database_connection, utc_now_string


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load(value, default):
    if value is None:
        return default
    return json.loads(value)


def load_members(club_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT viewer_id, payload_json
            FROM club_member_state
            WHERE club_id = ?
            ORDER BY viewer_id
            """,
            (int(club_id),),
        ).fetchall()
    return {str(row["viewer_id"]): _load(row["payload_json"], {}) for row in rows}


def _lock_club_state(connection, club_id):
    """Serialize club-member writes with permanent award-counter updates."""
    sql = ("SELECT club_id FROM clubs WHERE club_id=? FOR NO KEY UPDATE"
           if database.DATABASE_ENGINE == "postgresql"
           else "UPDATE clubs SET club_id=club_id WHERE club_id=? RETURNING club_id")
    if connection.execute(sql, (int(club_id),)).fetchone() is None:
        raise ValueError("The club no longer exists.")


def _save_members(connection, club_id, members, *, source_updated_at=None):
    now = utc_now_string()
    rows = [
        (int(club_id), str(viewer_id),
         str(member.get("name") or member.get("trainer_name") or
             member.get("display_name") or viewer_id),
         str(member.get("status") or "active"), _dump(member), source_updated_at, now)
        for viewer_id, member in members.items()
    ]
    if rows:
        connection.executemany(
            """
            INSERT INTO club_member_state (
                club_id, viewer_id, trainer_name, membership_status,
                payload_json, source_updated_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (club_id, viewer_id) DO UPDATE SET
                trainer_name = excluded.trainer_name,
                membership_status = excluded.membership_status,
                payload_json = excluded.payload_json,
                source_updated_at = excluded.source_updated_at,
                updated_at = excluded.updated_at
            """,
            rows,
        )


def save_members(club_id, members, *, source_updated_at=None, preserve_awards=False):
    """Persist a snapshot; normal sync cannot overwrite newer permanent counters."""
    club_id = int(club_id)
    normalized = {str(key): copy.deepcopy(value) for key, value in members.items()}
    with database_connection() as connection:
        _lock_club_state(connection, club_id)
        if preserve_awards:
            for row in connection.execute(
                "SELECT viewer_id,payload_json FROM club_member_state WHERE club_id=?", (club_id,)
            ).fetchall():
                member = normalized.get(str(row["viewer_id"]))
                if member is not None:
                    stored = _load(row["payload_json"], {})
                    if "awards" in stored:
                        member["awards"] = stored["awards"]
        _save_members(connection, club_id, normalized, source_updated_at=source_updated_at)
    if preserve_awards:
        for viewer_id, member in members.items():
            if "awards" in normalized[str(viewer_id)]:
                member["awards"] = normalized[str(viewer_id)]["awards"]


def apply_monthly_award_counters(club_id, month, awards, members):
    """Claim a month and persist its permanent counters in the same transaction."""
    winners = {
        "MVP": awards["MVP"]["winner"], "FMVP": awards["FMVP"], "ROM": awards["ROM"],
        "MIP": awards["MIP"], "CPOM": awards["CPOM"], "POM": awards["POM"]["winner"],
    }
    winners = {key: str(viewer) for key, viewer in winners.items()
               if viewer and str(viewer) in members}
    changed = {}
    existing_viewers = set()
    with database_connection() as connection:
        _lock_club_state(connection, club_id)
        marker = connection.execute(
            "UPDATE club_monthly_award_state SET counters_applied_at=? "
            "WHERE club_id=? AND period_key=? AND counters_applied_at IS NULL",
            (utc_now_string(), int(club_id), str(month)),
        )
        applied = marker.rowcount == 1
        if not applied and connection.execute(
            "SELECT 1 FROM club_monthly_award_state WHERE club_id=? AND period_key=?",
            (int(club_id), str(month)),
        ).fetchone() is None:
            raise ValueError("Monthly awards must be stored before applying counters.")
        for viewer_id in sorted(set(winners.values())):
            row = connection.execute(
                "SELECT payload_json FROM club_member_state WHERE club_id=? AND viewer_id=?",
                (int(club_id), viewer_id),
            ).fetchone()
            if row is not None:
                existing_viewers.add(viewer_id)
            stored = _load(row["payload_json"], {}) if row is not None else {}
            # Preserve the newest persisted member metadata and counters.
            member = copy.deepcopy(stored or members[viewer_id])
            counter = member.setdefault("awards", copy.deepcopy(members[viewer_id].get("awards", {})))
            if applied:
                for award, winner in winners.items():
                    if winner == viewer_id:
                        counter[award] = True if award == "ROM" else int(counter.get(award, 0)) + 1
            changed[viewer_id] = member
        if applied:
            _save_members(connection, club_id, {
                viewer: member for viewer, member in changed.items() if viewer not in existing_viewers
            })
            if existing_viewers:
                connection.executemany(
                    "UPDATE club_member_state SET payload_json=?, updated_at=? "
                    "WHERE club_id=? AND viewer_id=?",
                    [(_dump(changed[viewer]), utc_now_string(), int(club_id), viewer)
                     for viewer in sorted(existing_viewers)],
                )
    # Only update caller state once durable writes have committed.
    for viewer_id, member in changed.items():
        members[viewer_id]["awards"] = member["awards"]
    return applied


def load_onboarding_state(club_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT membership_baselined_at, membership_baseline_member_count,
                   historical_backfill_started_at,
                   historical_backfill_completed_at,
                   historical_backfill_last_attempt_at
            FROM club_onboarding_state
            WHERE club_id = ?
            """,
            (int(club_id),),
        ).fetchone()
    return None if row is None else dict(row)


def touch_historical_backfill(club_id, *, completed=False):
    """Record a safe, retryable historical onboarding attempt."""
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO club_onboarding_state (
                club_id, historical_backfill_started_at,
                historical_backfill_last_attempt_at,
                historical_backfill_completed_at
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT (club_id) DO UPDATE SET
                historical_backfill_started_at = COALESCE(
                    club_onboarding_state.historical_backfill_started_at,
                    excluded.historical_backfill_started_at
                ),
                historical_backfill_last_attempt_at =
                    excluded.historical_backfill_last_attempt_at,
                historical_backfill_completed_at = CASE
                    WHEN excluded.historical_backfill_completed_at IS NOT NULL
                    THEN COALESCE(
                        club_onboarding_state.historical_backfill_completed_at,
                        excluded.historical_backfill_completed_at
                    )
                    ELSE club_onboarding_state.historical_backfill_completed_at
                END
            """,
            (int(club_id), now, now, now if completed else None),
        )


def _replace_json_rows(club_id, table, key_column, values):
    now = utc_now_string()
    club_id = int(club_id)
    values = dict(values)
    with database_connection() as connection:
        connection.execute(f"DELETE FROM {table} WHERE club_id = ?", (club_id,))
        for key, payload in values.items():
            connection.execute(
                f"""
                INSERT INTO {table} (club_id, {key_column}, payload_json, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (club_id, str(key), _dump(payload), now),
            )


def load_strikes(club_id):
    with database_connection() as connection:
        rows = connection.execute(
            "SELECT viewer_id, payload_json FROM club_strike_state WHERE club_id = ?",
            (int(club_id),),
        ).fetchall()
    return {str(row["viewer_id"]): _load(row["payload_json"], {}) for row in rows}


def save_strikes(club_id, strikes):
    _replace_json_rows(club_id, "club_strike_state", "viewer_id", strikes)


def load_weekly_results(club_id):
    result = {}
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT period_key, week_key, payload_json
            FROM club_weekly_state
            WHERE club_id = ?
            ORDER BY period_key, week_key
            """,
            (int(club_id),),
        ).fetchall()
    for row in rows:
        result.setdefault(str(row["period_key"]), {})[str(row["week_key"])] = _load(
            row["payload_json"], {}
        )
    return result


def save_weekly_results(club_id, weekly_results):
    club_id = int(club_id)
    now = utc_now_string()
    with database_connection() as connection:
        for period_key, weeks in dict(weekly_results).items():
            for week_key, payload in dict(weeks).items():
                connection.execute(
                    """
                    INSERT INTO club_weekly_state (
                        club_id, period_key, week_key, payload_json,
                        finalized_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (club_id, period_key, week_key) DO NOTHING
                    """,
                    (club_id, str(period_key), str(week_key), _dump(payload), now, now),
                )


def load_monthly_awards(club_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT period_key, payload_json
            FROM club_monthly_award_state
            WHERE club_id = ?
            ORDER BY period_key
            """,
            (int(club_id),),
        ).fetchall()
    return {str(row["period_key"]): _load(row["payload_json"], {}) for row in rows}


def save_monthly_awards(club_id, awards):
    club_id = int(club_id)
    now = utc_now_string()
    with database_connection() as connection:
        for period_key, payload in dict(awards).items():
            connection.execute(
                """
                INSERT INTO club_monthly_award_state (
                    club_id, period_key, payload_json, updated_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT (club_id, period_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (club_id, str(period_key), _dump(payload), now),
            )


def award_counters_applied(club_id, period_key):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT counters_applied_at
            FROM club_monthly_award_state
            WHERE club_id = ? AND period_key = ?
            """,
            (int(club_id), str(period_key)),
        ).fetchone()
    return row is not None and row["counters_applied_at"] is not None


def mark_award_counters_applied(club_id, period_key):
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE club_monthly_award_state
            SET counters_applied_at = COALESCE(counters_applied_at, ?)
            WHERE club_id = ? AND period_key = ?
            """,
            (utc_now_string(), int(club_id), str(period_key)),
        )


def load_rank_history(club_id):
    with database_connection() as connection:
        rows = connection.execute(
            "SELECT period_key, rank FROM club_rank_history WHERE club_id = ?",
            (int(club_id),),
        ).fetchall()
    return {
        str(row["period_key"]): {"rank": row["rank"]}
        for row in rows
    }


def save_rank_history(club_id, history):
    now = utc_now_string()
    with database_connection() as connection:
        for period_key, value in dict(history).items():
            rank = value.get("rank") if isinstance(value, dict) else value
            connection.execute(
                """
                INSERT INTO club_rank_history (club_id, period_key, rank, recorded_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (club_id, period_key) DO UPDATE SET
                    rank = excluded.rank,
                    recorded_at = excluded.recorded_at
                """,
                (int(club_id), str(period_key), rank, now),
            )


def load_future_excuses(club_id):
    with database_connection() as connection:
        rows = connection.execute(
            "SELECT viewer_id, starts_on FROM club_future_excuses WHERE club_id = ?",
            (int(club_id),),
        ).fetchall()
    return {str(row["viewer_id"]): str(row["starts_on"]) for row in rows}


def save_future_excuses(club_id, excuses):
    club_id = int(club_id)
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute("DELETE FROM club_future_excuses WHERE club_id = ?", (club_id,))
        for viewer_id, starts_on in dict(excuses).items():
            connection.execute(
                """
                INSERT INTO club_future_excuses (
                    club_id, viewer_id, starts_on, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (club_id, str(viewer_id), str(starts_on), now),
            )


def load_monthly_discipline(club_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT period_key, strike_count
            FROM club_monthly_discipline_state
            WHERE club_id = ?
            ORDER BY period_key
            """,
            (int(club_id),),
        ).fetchall()
    return {str(row["period_key"]): int(row["strike_count"]) for row in rows}


def save_monthly_discipline(club_id, history):
    now = utc_now_string()
    with database_connection() as connection:
        for period_key, strike_count in dict(history).items():
            connection.execute(
                """
                INSERT INTO club_monthly_discipline_state (
                    club_id, period_key, strike_count, updated_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT (club_id, period_key) DO UPDATE SET
                    strike_count = excluded.strike_count,
                    updated_at = excluded.updated_at
                """,
                (int(club_id), str(period_key), int(strike_count), now),
            )


def upsert_snapshot(
    club_id,
    period_key,
    payload,
    *,
    snapshot_type="current",
    source_updated_at=None,
    finalized=False,
):
    if snapshot_type not in {"current", "historical_final", "manual_repair"}:
        raise ValueError("Unsupported club snapshot type.")
    now = utc_now_string()
    finalized_at = now if finalized else None
    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO club_snapshots (
                club_id, period_key, snapshot_type, source_updated_at,
                payload_json, captured_at, finalized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (club_id, period_key, snapshot_type) DO UPDATE SET
                source_updated_at = excluded.source_updated_at,
                payload_json = CASE
                    WHEN club_snapshots.snapshot_type = 'historical_final'
                         AND club_snapshots.finalized_at IS NOT NULL
                    THEN club_snapshots.payload_json
                    ELSE excluded.payload_json
                END,
                captured_at = CASE
                    WHEN club_snapshots.snapshot_type = 'historical_final'
                         AND club_snapshots.finalized_at IS NOT NULL
                    THEN club_snapshots.captured_at
                    ELSE excluded.captured_at
                END,
                finalized_at = COALESCE(club_snapshots.finalized_at,
                                        excluded.finalized_at)
            """,
            (
                int(club_id),
                str(period_key),
                snapshot_type,
                source_updated_at,
                _dump(payload),
                now,
                finalized_at,
            ),
        )


def load_historical_months(club_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT period_key, snapshot_type, payload_json
            FROM club_snapshots
            WHERE club_id = ?
            ORDER BY period_key,
                     CASE snapshot_type
                         WHEN 'current' THEN 1
                         WHEN 'historical_final' THEN 2
                         WHEN 'manual_repair' THEN 3
                     END
            """,
            (int(club_id),),
        ).fetchall()
    result = {}
    for row in rows:
        result[str(row["period_key"])] = _load(row["payload_json"], {})
    return result


def load_finalized_month_keys(club_id):
    """Return finalized historical periods without loading snapshot payloads."""
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT DISTINCT period_key FROM club_snapshots
            WHERE club_id = ?
              AND snapshot_type IN ('historical_final', 'manual_repair')
              AND finalized_at IS NOT NULL
            """,
            (int(club_id),),
        ).fetchall()
    return {str(row["period_key"]) for row in rows}


def snapshot_is_finalized(club_id, period_key):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT 1 FROM club_snapshots
            WHERE club_id = ? AND period_key = ?
              AND snapshot_type IN ('historical_final', 'manual_repair')
              AND finalized_at IS NOT NULL
            """,
            (int(club_id), str(period_key)),
        ).fetchone()
    return row is not None


def load_reports(club_id, report_type=None, *, pending_only=False):
    query = "SELECT report_key, content_json FROM club_reports WHERE club_id = ?"
    parameters = [int(club_id)]
    if report_type is not None:
        query += " AND report_type = ?"
        parameters.append(str(report_type))
    if pending_only:
        query += " AND posted_at IS NULL"
    with database_connection() as connection:
        rows = connection.execute(query, parameters).fetchall()
    return {str(row["report_key"]): _load(row["content_json"], {}) for row in rows}


def load_weekly_reports(club_id, *, pending_only=False):
    return load_reports(club_id, "weekly", pending_only=pending_only)


def load_monthly_reports(club_id, *, pending_only=False):
    reports = load_reports(club_id, "monthly", pending_only=pending_only)
    return {
        key.removeprefix("monthly-"): content
        for key, content in reports.items()
    }


def save_report(club_id, report_key, report_type, period_key, content):
    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO club_reports (
                club_id, report_key, report_type, period_key,
                content_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (club_id, report_key) DO UPDATE SET
                content_json = excluded.content_json,
                report_type = excluded.report_type,
                period_key = excluded.period_key
            WHERE club_reports.posted_at IS NULL
            """,
            (
                int(club_id),
                str(report_key),
                str(report_type),
                str(period_key),
                _dump(content),
                utc_now_string(),
            ),
        )


def mark_report_imported_posted(club_id, report_key):
    """Preserve a legacy delivery marker without pretending to know IDs."""
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE club_reports
            SET posted_at = COALESCE(posted_at, ?)
            WHERE club_id = ? AND report_key = ?
            """,
            (utc_now_string(), int(club_id), str(report_key)),
        )


def delete_unposted_report(club_id, report_key):
    with database_connection() as connection:
        connection.execute(
            "DELETE FROM club_reports WHERE club_id = ? AND report_key = ? AND posted_at IS NULL",
            (int(club_id), str(report_key)),
        )


def claim_report_delivery(club_id, report_key, *, stale_after_seconds=600):
    token = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    stale_before = (now - timedelta(seconds=stale_after_seconds)).isoformat()
    with database_connection() as connection:
        report = connection.execute(
            """
            SELECT posted_at FROM club_reports
            WHERE club_id = ? AND report_key = ?
            """,
            (int(club_id), str(report_key)),
        ).fetchone()
        if report is None or report["posted_at"] is not None:
            return None
        connection.execute(
            """
            DELETE FROM club_report_delivery_claims
            WHERE club_id = ? AND report_key = ? AND claimed_at < ?
            """,
            (int(club_id), str(report_key), stale_before),
        )
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO club_report_delivery_claims (
                club_id, report_key, claim_token, claimed_at
            ) VALUES (?, ?, ?, ?)
            """,
            (int(club_id), str(report_key), token, now.isoformat()),
        )
        return token if cursor.rowcount == 1 else None


def complete_report_delivery(club_id, report_key, token, channel_id, message_id):
    now = utc_now_string()
    with database_connection() as connection:
        claim = connection.execute(
            """
            SELECT 1 FROM club_report_delivery_claims
            WHERE club_id = ? AND report_key = ? AND claim_token = ?
            """,
            (int(club_id), str(report_key), str(token)),
        ).fetchone()
        if claim is None:
            return False
        connection.execute(
            """
            UPDATE club_reports
            SET posted_at = ?, channel_id = ?, message_id = ?
            WHERE club_id = ? AND report_key = ? AND posted_at IS NULL
            """,
            (now, str(channel_id), str(message_id), int(club_id), str(report_key)),
        )
        connection.execute(
            "DELETE FROM club_report_delivery_claims WHERE club_id = ? AND report_key = ?",
            (int(club_id), str(report_key)),
        )
        return True


def release_report_delivery(club_id, report_key, token):
    with database_connection() as connection:
        connection.execute(
            """
            DELETE FROM club_report_delivery_claims
            WHERE club_id = ? AND report_key = ? AND claim_token = ?
            """,
            (int(club_id), str(report_key), str(token)),
        )


def record_legacy_import(club_id, source_name, source_digest, summary):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO club_legacy_imports (
                club_id, source_name, source_digest, summary_json, imported_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                int(club_id),
                str(source_name),
                str(source_digest),
                _dump(summary),
                utc_now_string(),
            ),
        )
        return cursor.rowcount == 1


def legacy_import_digest(club_id, source_name):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT source_digest FROM club_legacy_imports
            WHERE club_id = ? AND source_name = ?
            """,
            (int(club_id), str(source_name)),
        ).fetchone()
    return None if row is None else str(row["source_digest"])


def mark_existing_membership_events_delivered(club_id):
    now = utc_now_string()
    with database_connection() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO club_membership_event_deliveries (
                membership_event_id, delivered_at
            )
            SELECT membership_event_id, ?
            FROM club_membership_events
            WHERE club_id = ?
            """,
            (now, int(club_id)),
        )


def seed_legacy_membership_history(club_id, members, status_state=None):
    """Create a silent membership baseline from the pre-database tracker."""
    club_id = int(club_id)
    now = utc_now_string()
    prior_joined_at = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    status_members = dict((status_state or {}).get("members") or {})
    viewer_ids = set(map(str, members or {})) | set(map(str, status_members))
    with database_connection() as connection:
        for viewer_id in sorted(viewer_ids):
            member = dict((members or {}).get(viewer_id) or {})
            tracked = dict(status_members.get(viewer_id) or {})
            trainer_name = str(
                member.get("name")
                or member.get("trainer_name")
                or tracked.get("name")
                or viewer_id
            )
            status = str(member.get("status") or "").casefold()
            active = bool(
                tracked.get("active")
                if "active" in tracked
                else status in {"new", "veteran", "active"}
            )
            has_left = bool(tracked.get("has_left") or status == "left")
            rows = connection.execute(
                """
                SELECT membership_id, left_at
                FROM club_memberships
                WHERE club_id = ? AND viewer_id = ?
                ORDER BY membership_id
                """,
                (club_id, viewer_id),
            ).fetchall()
            active_row = next((row for row in rows if row["left_at"] is None), None)
            has_closed_row = any(row["left_at"] is not None for row in rows)

            # An inactive row that is currently open will itself become the
            # historical closed membership below. Only synthesize a separate
            # closed interval when the legacy tracker proves an earlier leave
            # that is not represented by that transition.
            if has_left and not has_closed_row and (active or active_row is None):
                connection.execute(
                    """
                    INSERT INTO club_memberships (
                        club_id, viewer_id, trainer_name,
                        joined_at, left_at, last_synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (club_id, viewer_id, trainer_name, prior_joined_at, now, now),
                )
            if active:
                if active_row is None:
                    connection.execute(
                        """
                        INSERT INTO club_memberships (
                            club_id, viewer_id, trainer_name,
                            joined_at, last_synced_at
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (club_id, viewer_id, trainer_name, now, now),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE club_memberships
                        SET trainer_name = ?, last_synced_at = ?
                        WHERE membership_id = ?
                        """,
                        (trainer_name, now, int(active_row["membership_id"])),
                    )
            elif active_row is not None:
                connection.execute(
                    """
                    UPDATE club_memberships
                    SET trainer_name = ?, left_at = ?, last_synced_at = ?
                    WHERE membership_id = ?
                    """,
                    (trainer_name, now, now, int(active_row["membership_id"])),
                )


def claim_membership_events(club_id, *, stale_after_seconds=600):
    token = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    stale_before = (now - timedelta(seconds=stale_after_seconds)).isoformat()
    claimed = []
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE club_membership_event_deliveries
            SET claim_token = NULL, claimed_at = NULL
            WHERE delivered_at IS NULL AND claimed_at < ?
            """,
            (stale_before,),
        )
        rows = connection.execute(
            """
            SELECT e.membership_event_id, e.viewer_id, e.event_type,
                   e.trainer_name, e.occurred_at
            FROM club_membership_events AS e
            LEFT JOIN club_membership_event_deliveries AS d
              ON d.membership_event_id = e.membership_event_id
            WHERE e.club_id = ?
              AND (d.membership_event_id IS NULL OR (
                    d.delivered_at IS NULL AND d.claim_token IS NULL
              ))
            ORDER BY e.membership_event_id
            """,
            (int(club_id),),
        ).fetchall()
        for row in rows:
            cursor = connection.execute(
                """
                INSERT INTO club_membership_event_deliveries (
                    membership_event_id, claim_token, claimed_at
                ) VALUES (?, ?, ?)
                ON CONFLICT (membership_event_id) DO UPDATE SET
                    claim_token = excluded.claim_token,
                    claimed_at = excluded.claimed_at
                WHERE club_membership_event_deliveries.delivered_at IS NULL
                  AND club_membership_event_deliveries.claim_token IS NULL
                """,
                (row["membership_event_id"], token, now.isoformat()),
            )
            if cursor.rowcount == 1:
                claimed.append(
                    {
                        "membership_event_id": int(row["membership_event_id"]),
                        "viewer_id": str(row["viewer_id"]),
                        "event_type": str(row["event_type"]),
                        "name": str(row["trainer_name"]),
                        "claim_token": token,
                    }
                )
    return claimed


def complete_membership_event_delivery(
    membership_event_id,
    token,
    *,
    channel_id,
    message_id,
):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE club_membership_event_deliveries
            SET delivered_at = ?, channel_id = ?, message_id = ?,
                claim_token = NULL, claimed_at = NULL
            WHERE membership_event_id = ? AND claim_token = ?
              AND delivered_at IS NULL
            """,
            (
                utc_now_string(),
                str(channel_id),
                str(message_id),
                int(membership_event_id),
                str(token),
            ),
        )
        return cursor.rowcount == 1


def release_membership_event_delivery(membership_event_id, token):
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE club_membership_event_deliveries
            SET claim_token = NULL, claimed_at = NULL
            WHERE membership_event_id = ? AND claim_token = ?
              AND delivered_at IS NULL
            """,
            (int(membership_event_id), str(token)),
        )
