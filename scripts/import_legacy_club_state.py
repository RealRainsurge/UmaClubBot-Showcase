#!/usr/bin/env python3
"""Preview or apply the one-time Phase 4 club-state import."""

import argparse
import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from Game.database import initialize_database  # noqa: E402
from Game.legacy_club_import import import_legacy_state  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--club-id", type=int, required=True)
    parser.add_argument("--project-root", default=str(PROJECT_ROOT))
    parser.add_argument("--apply", action="store_true")
    arguments = parser.parse_args()
    initialize_database()
    summary = import_legacy_state(
        arguments.project_root,
        arguments.club_id,
        dry_run=not arguments.apply,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
