#!/usr/bin/env python3
"""Generate a backup key for direct entry into a host secret manager."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from Game.backups import generate_backup_key  # noqa: E402


if __name__ == "__main__":
    print(generate_backup_key())
