#!/usr/bin/env python3
"""Create one encrypted UmaClubBot database recovery point."""

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from Game.backups import (  # noqa: E402
    DEFAULT_DAILY_RETENTION,
    DEFAULT_MONTHLY_RETENTION,
    BackupError,
    create_backup,
    load_backup_key,
)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Create and immediately verify an encrypted database backup."
    )
    parser.add_argument(
        "--backup-root",
        default=os.environ.get("UMACLUB_BACKUP_ROOT", "/backups"),
        help="Private backup directory (default: UMACLUB_BACKUP_ROOT or /backups).",
    )
    parser.add_argument(
        "--engine",
        choices=("sqlite", "postgresql"),
        default=os.environ.get("UMACLUB_DATABASE_ENGINE", "sqlite"),
        help="Explicit source engine; defaults safely to sqlite until cutover.",
    )
    parser.add_argument(
        "--daily-retention",
        type=int,
        default=int(
            os.environ.get(
                "UMACLUB_BACKUP_DAILY_RETENTION",
                DEFAULT_DAILY_RETENTION,
            )
        ),
    )
    parser.add_argument(
        "--monthly-retention",
        type=int,
        default=int(
            os.environ.get(
                "UMACLUB_BACKUP_MONTHLY_RETENTION",
                DEFAULT_MONTHLY_RETENTION,
            )
        ),
    )
    parser.add_argument(
        "--sqlite-path",
        default=os.environ.get("UMACLUB_DATABASE_PATH"),
        help="Override SQLite source path when DATABASE_URL is not set.",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    engine = args.engine
    if engine == "postgresql":
        source = os.environ.get("DATABASE_URL")
        if not source:
            print(
                "Backup failed: DATABASE_URL is required for PostgreSQL backups.",
                file=sys.stderr,
            )
            return 1
    else:
        source = args.sqlite_path or str(PROJECT_ROOT / "game_data.db")

    try:
        result = create_backup(
            engine=engine,
            source=source,
            backup_root=args.backup_root,
            master_key=load_backup_key(),
            daily_retention=args.daily_retention,
            monthly_retention=args.monthly_retention,
        )
    except (BackupError, OSError, ValueError) as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1

    print(
        json.dumps(
            {
                "status": "verified",
                "engine": engine,
                "daily_manifest": str(result.daily_manifest),
                "monthly_manifest": str(result.monthly_manifest),
                "removed_daily": result.removed_daily,
                "removed_monthly": result.removed_monthly,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
