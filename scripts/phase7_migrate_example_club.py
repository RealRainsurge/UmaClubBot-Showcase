"""Create, rehearse, and optionally apply the Phase 7 Example Club snapshot."""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Game.phase7_migration import (  # noqa: E402
    apply_snapshot_to_source,
    create_snapshot,
    rehearse_snapshot,
    seal_snapshot,
)


def parser():
    result = argparse.ArgumentParser(
        description=(
            "Back up and reconcile the existing Example Club snapshot. The "
            "default is a backup plus rehearsal only."
        )
    )
    result.add_argument("--source-root", required=True, type=Path)
    result.add_argument("--backup-parent", required=True, type=Path)
    result.add_argument("--snapshot-name")
    result.add_argument("--apply", action="store_true")
    result.add_argument("--maintenance-confirmed", action="store_true")
    result.add_argument("--bot-stopped", action="store_true")
    return result


def run(args):
    if args.apply and not (args.maintenance_confirmed and args.bot_stopped):
        raise RuntimeError(
            "--apply requires both --maintenance-confirmed and --bot-stopped."
        )
    backup_dir = create_snapshot(
        args.source_root,
        args.backup_parent,
        snapshot_name=args.snapshot_name,
    )
    rehearsal = rehearse_snapshot(backup_dir)
    applied = None
    if args.apply:
        applied = apply_snapshot_to_source(args.source_root, backup_dir)
    seal_snapshot(backup_dir)
    return {
        "mode": "applied" if args.apply else "rehearsal_only",
        "backup": str(backup_dir),
        "rehearsal": rehearsal,
        "application": applied,
    }


def main():
    summary = run(parser().parse_args())
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
