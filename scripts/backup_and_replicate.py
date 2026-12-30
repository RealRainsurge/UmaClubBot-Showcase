#!/usr/bin/env python3
"""Create a verified encrypted backup and replicate it to private R2 storage."""

import json
import os
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Game.backups import create_backup, load_backup_key  # noqa: E402
from Game.offsite_backups import replicate_backup  # noqa: E402


def _positive_retention(name, default):
    value = int(os.environ.get(name, default))
    if value < 1:
        raise ValueError(f"{name} must be positive.")
    return value


def main():
    engine = os.environ.get("UMACLUB_DATABASE_ENGINE", "postgresql").strip().lower()
    if engine == "postgresql":
        source = os.environ.get("DATABASE_URL")
        if not source:
            raise SystemExit("Backup failed: DATABASE_URL is required.")
    elif engine == "sqlite":
        source = os.environ.get("UMACLUB_DATABASE_PATH", "/data/game_data.db")
    else:
        raise SystemExit("Backup failed: unsupported database engine.")

    daily_retention = _positive_retention(
        "UMACLUB_BACKUP_DAILY_RETENTION",
        30,
    )
    monthly_retention = _positive_retention(
        "UMACLUB_BACKUP_MONTHLY_RETENTION",
        12,
    )
    master_key = load_backup_key()
    with tempfile.TemporaryDirectory(prefix="umaclub-replicated-backup-") as temp_name:
        result = create_backup(
            engine=engine,
            source=source,
            backup_root=temp_name,
            master_key=master_key,
            daily_retention=daily_retention,
            monthly_retention=monthly_retention,
        )
        replicated = replicate_backup(result, master_key=master_key)

    print(
        json.dumps(
            {
                "status": "verified_offsite_backup_complete",
                "backup_id": replicated.backup_id,
                "created_at": replicated.created_at,
                "removed_daily": replicated.removed_daily,
                "removed_monthly": replicated.removed_monthly,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
