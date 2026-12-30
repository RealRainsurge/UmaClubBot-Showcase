#!/usr/bin/env python3
"""Verify or restore an encrypted UmaClubBot database backup."""

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from Game.backups import (  # noqa: E402
    BackupError,
    load_backup_key,
    restore_postgres_to_clean_database,
    restore_sqlite_to_clean_path,
    verify_backup,
)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Verify a recovery point or restore it into a clean target."
    )
    parser.add_argument("manifest", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--restore-sqlite",
        type=Path,
        help="Restore into this nonexistent SQLite path.",
    )
    action.add_argument(
        "--restore-postgres",
        action="store_true",
        help="Restore into the empty database named by RESTORE_DATABASE_URL.",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        key = load_backup_key()
        if args.restore_sqlite:
            result = restore_sqlite_to_clean_path(
                args.manifest,
                args.restore_sqlite,
                master_key=key,
            )
            operation = "sqlite_restore"
        elif args.restore_postgres:
            target_url = os.environ.get("RESTORE_DATABASE_URL")
            if not target_url:
                raise BackupError(
                    "RESTORE_DATABASE_URL is required for a PostgreSQL restore drill."
                )
            result = restore_postgres_to_clean_database(
                args.manifest,
                target_url,
                master_key=key,
            )
            operation = "postgresql_restore"
        else:
            result = verify_backup(args.manifest, master_key=key)
            operation = "verification"
    except (BackupError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Restore operation failed: {exc}", file=sys.stderr)
        return 1

    print(
        json.dumps(
            {"status": "passed", "operation": operation, "result": result},
            default=str,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
