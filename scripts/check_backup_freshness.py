#!/usr/bin/env python3
"""Exit nonzero when the latest verified off-site backup is missing or stale."""

import json
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Game.offsite_backups import check_backup_freshness  # noqa: E402


def main():
    maximum = float(os.environ.get("UMACLUB_BACKUP_MAX_AGE_HOURS", "26"))
    result = check_backup_freshness(max_age_hours=maximum)
    print(
        json.dumps(
            {
                "status": "verified_offsite_backup_fresh",
                "backup_id": result["marker"]["backup_id"],
                "age_hours": round(result["age_hours"], 3),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
