#!/usr/bin/env python3
"""Perform the guarded Phase 8 SQLite to PostgreSQL cutover."""

import argparse
import json
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Game.postgresql_cutover import migrate_sqlite_to_postgresql  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-sqlite", required=True)
    parser.add_argument("--expected-source-sha256", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is required.")
    result = migrate_sqlite_to_postgresql(
        args.source_sqlite,
        database_url,
        expected_source_sha256=args.expected_source_sha256,
    )
    report_path = Path(args.report).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Cutover reconciled successfully. Report: {report_path}")


if __name__ == "__main__":
    main()
