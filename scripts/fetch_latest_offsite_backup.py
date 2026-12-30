#!/usr/bin/env python3
"""Fetch and verify the latest off-site recovery point for a restore drill."""

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Game.backups import load_backup_key  # noqa: E402
from Game.offsite_backups import fetch_latest_backup  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "destination",
        type=Path,
        help="A clean destination directory that does not already exist.",
    )
    args = parser.parse_args()
    manifest = fetch_latest_backup(
        args.destination,
        master_key=load_backup_key(),
    )
    print(manifest)


if __name__ == "__main__":
    main()
