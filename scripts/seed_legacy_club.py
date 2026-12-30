"""Idempotently attach the legacy single-club rows to one approved install."""

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def utc_now_string():
    return datetime.now(timezone.utc).isoformat()


def parser():
    result = argparse.ArgumentParser(
        description=(
            "Seed the verified legacy club after Phase 1. Without --apply, "
            "the transaction is rolled back after validation."
        )
    )
    result.add_argument("--database", required=True, type=Path)
    result.add_argument("--circle-id", required=True)
    result.add_argument("--club-name", required=True)
    result.add_argument("--guild-id", required=True)
    result.add_argument("--owner-discord-id", required=True)
    result.add_argument("--leader-viewer-id", required=True)
    result.add_argument("--officer-role-id")
    result.add_argument("--bot-channel-id")
    result.add_argument("--weekly-channel-id")
    result.add_argument("--monthly-channel-id")
    result.add_argument("--member-status-channel-id")
    result.add_argument("--ura-league-channel-id")
    result.add_argument("--pass-quota", type=int, default=21_000_000)
    result.add_argument("--warning-quota", type=int, default=18_000_000)
    result.add_argument("--apply", action="store_true")
    return result


def seed(args):
    if args.warning_quota > args.pass_quota:
        raise ValueError("warning quota cannot exceed pass quota")
    warning_zone_enabled = args.warning_quota < args.pass_quota
    stored_warning_quota = (
        args.warning_quota
        if warning_zone_enabled
        else max(0, args.pass_quota - 1)
    )
    if not args.database.is_file():
        raise FileNotFoundError(args.database)

    connection = sqlite3.connect(args.database, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute(
            "SELECT MAX(version) AS version FROM schema_migrations"
        ).fetchone()
        if version is None or int(version["version"] or 0) < 2:
            raise RuntimeError("The database has not completed Phase 1 migration v2.")

        legacy = connection.execute(
            "SELECT * FROM clubs WHERE club_id = 1"
        ).fetchone()
        if legacy is None:
            raise RuntimeError("The legacy club placeholder (club_id 1) is missing.")
        if legacy["circle_id"] not in (None, str(args.circle_id)):
            raise RuntimeError(
                "club_id 1 is already assigned to a different circle; refusing."
            )

        conflicting = connection.execute(
            "SELECT club_id FROM clubs WHERE circle_id = ? AND club_id != 1",
            (str(args.circle_id),),
        ).fetchone()
        if conflicting is not None:
            raise RuntimeError("That circle is already assigned to another club.")

        now = utc_now_string()
        connection.execute(
            """
            UPDATE clubs
            SET circle_id = ?, club_name = ?, leader_viewer_id = ?,
                status = 'active', verified_at = COALESCE(verified_at, ?),
                updated_at = ?
            WHERE club_id = 1
            """,
            (
                str(args.circle_id),
                args.club_name,
                str(args.leader_viewer_id),
                now,
                now,
            ),
        )
        connection.execute(
            """
            INSERT INTO guild_installations (
                club_id, guild_id, verified_owner_discord_id,
                officer_role_id, bot_channel_id, weekly_channel_id,
                monthly_channel_id, member_status_channel_id,
                ura_league_channel_id, pass_quota, warning_quota,
                warning_zone_enabled,
                status, created_at, updated_at, verified_at
            ) VALUES (
                1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?
            )
            ON CONFLICT (club_id) DO UPDATE SET
                guild_id = excluded.guild_id,
                verified_owner_discord_id = excluded.verified_owner_discord_id,
                officer_role_id = excluded.officer_role_id,
                bot_channel_id = excluded.bot_channel_id,
                weekly_channel_id = excluded.weekly_channel_id,
                monthly_channel_id = excluded.monthly_channel_id,
                member_status_channel_id = excluded.member_status_channel_id,
                ura_league_channel_id = excluded.ura_league_channel_id,
                pass_quota = excluded.pass_quota,
                warning_quota = excluded.warning_quota,
                warning_zone_enabled = excluded.warning_zone_enabled,
                status = 'active',
                updated_at = excluded.updated_at,
                verified_at = COALESCE(
                    guild_installations.verified_at, excluded.verified_at
                )
            """,
            (
                str(args.guild_id),
                str(args.owner_discord_id),
                args.officer_role_id,
                args.bot_channel_id,
                args.weekly_channel_id,
                args.monthly_channel_id,
                args.member_status_channel_id,
                args.ura_league_channel_id,
                args.pass_quota,
                stored_warning_quota,
                int(warning_zone_enabled),
                now,
                now,
                now,
            ),
        )
        connection.execute(
            """
            INSERT INTO club_audit_log (
                club_id, installation_id, actor_discord_id, event_type,
                target_type, target_id, details_json, created_at
            )
            SELECT 1, installation_id, ?, 'legacy_club_seeded',
                   'club', '1', '{"source":"phase1_seed"}', ?
            FROM guild_installations
            WHERE club_id = 1
              AND NOT EXISTS (
                  SELECT 1 FROM club_audit_log
                  WHERE club_id = 1 AND event_type = 'legacy_club_seeded'
              )
            """,
            (str(args.owner_discord_id), now),
        )

        if args.apply:
            connection.commit()
            return "applied"
        connection.rollback()
        return "validated (dry run; no changes saved)"
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def main():
    args = parser().parse_args()
    print(f"Legacy club seed {seed(args)}.")


if __name__ == "__main__":
    main()
