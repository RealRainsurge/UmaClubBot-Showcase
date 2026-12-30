#!/usr/bin/env python3
"""Generate PostgreSQL migration 0001 from the version-one global contract."""

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Game.migration_sql import SQLITE_BASELINE_SQL, SQLITE_STAR_PIECES_SQL  # noqa: E402


TARGET = ROOT / "migrations" / "postgresql" / "0001_global_game_schema.sql"


def translate(sql):
    sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY")
    sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", sql)
    sql = re.sub(
        r"(?m)^(\s*[A-Za-z][A-Za-z0-9_]*_id\s+)INTEGER\b",
        r"\1BIGINT",
        sql,
    )
    sql = re.sub(
        r"(?m)^(\s*user_id\s+)INTEGER\b",
        r"\1BIGINT",
        sql,
    )
    sql = re.sub(
        r"(?m)^(\s*updated_by\s+)INTEGER\b",
        r"\1BIGINT",
        sql,
    )
    return sql.strip()


def generated_sql():
    global_baseline = SQLITE_BASELINE_SQL.split("CREATE TABLE ura_seasons", 1)[0]
    body = translate(global_baseline + "\n\n" + SQLITE_STAR_PIECES_SQL)
    return (
        "-- Generated from Game/migration_sql.py by "
        "scripts/generate_postgresql_baseline.py.\n"
        "-- Global player/game tables only; club and URA scope begins in 0002.\n"
        "-- Do not edit this generated migration by hand.\n\n"
        "BEGIN;\n\n"
        + body
        + "\n\nCOMMIT;\n"
    )


def main(argv=None):
    expected = generated_sql()
    check = "--check" in (argv if argv is not None else sys.argv[1:])
    if check:
        if not TARGET.is_file() or TARGET.read_text(encoding="utf-8") != expected:
            print(
                "PostgreSQL migration 0001 is missing or differs from its source contract.",
                file=sys.stderr,
            )
            return 1
        print("PostgreSQL migration 0001 matches its source contract.")
        return 0
    TARGET.write_text(expected, encoding="utf-8")
    print(TARGET)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
