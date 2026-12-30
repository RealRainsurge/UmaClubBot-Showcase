"""Checksummed, transactional PostgreSQL schema migrations."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
POSTGRESQL_MIGRATIONS_DIR = PROJECT_ROOT / "migrations" / "postgresql"
MIGRATION_FILENAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
ADVISORY_LOCK_ID = 5_142_027_031


@dataclass(frozen=True)
class PostgreSQLMigration:
    version: int
    name: str
    path: Path
    sql: str

    @property
    def checksum(self):
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def discover_postgresql_migrations(directory=POSTGRESQL_MIGRATIONS_DIR):
    directory = Path(directory)
    migrations = []
    for path in sorted(directory.glob("*.sql")):
        match = MIGRATION_FILENAME.fullmatch(path.name)
        if match is None:
            raise RuntimeError(f"Invalid PostgreSQL migration filename: {path.name}")
        migrations.append(
            PostgreSQLMigration(
                version=int(match.group(1)),
                name=match.group(2),
                path=path,
                sql=path.read_text(encoding="utf-8"),
            )
        )
    versions = [migration.version for migration in migrations]
    expected = list(range(1, len(migrations) + 1))
    if versions != expected:
        raise RuntimeError(
            "PostgreSQL migrations must be contiguous from 0001; "
            f"found {versions}."
        )
    return tuple(migrations)


def migration_body(sql):
    """Remove only an optional outer BEGIN/COMMIT pair."""
    lines = sql.strip().splitlines()
    significant = [
        index
        for index, line in enumerate(lines)
        if line.strip() and not line.lstrip().startswith("--")
    ]
    if not significant:
        return ""
    first = significant[0]
    last = significant[-1]
    removed = set()
    if lines[first].strip().upper() == "BEGIN;":
        removed.add(first)
    if lines[last].strip().upper() == "COMMIT;":
        removed.add(last)
    return "\n".join(
        line for index, line in enumerate(lines) if index not in removed
    ).strip()


def migration_execution_body(migration):
    """Return executable SQL without changing an historical checksum."""
    body = migration_body(migration.sql)
    if migration.version == 4:
        legacy_copy = "SELECT 1, report_key, report_type, processed_at"
        timestamp_copy = (
            "SELECT 1, report_key, report_type, "
            "processed_at::timestamptz"
        )
        if legacy_copy not in body:
            raise RuntimeError(
                "PostgreSQL migration 0004 compatibility target is missing."
            )
        body = body.replace(legacy_copy, timestamp_copy, 1)
    return body


def apply_postgresql_migrations(database_url):
    """Apply every unapplied migration and reject edited migration history."""
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise RuntimeError(
            "PostgreSQL support requires psycopg. Install requirements.lock."
        ) from exc

    migrations = discover_postgresql_migrations()
    with psycopg.connect(database_url, autocommit=True, row_factory=dict_row) as connection:
        connection.execute("SELECT pg_advisory_lock(%s)", (ADVISORY_LOCK_ID,))
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS postgresql_schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    checksum TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            applied = {
                int(row["version"]): (row["name"], row["checksum"])
                for row in connection.execute(
                    """
                    SELECT version, name, checksum
                    FROM postgresql_schema_migrations
                    ORDER BY version
                    """
                ).fetchall()
            }
            known_versions = {migration.version for migration in migrations}
            unknown = sorted(set(applied) - known_versions)
            if unknown:
                raise RuntimeError(
                    "The database contains unknown PostgreSQL migrations: "
                    + ", ".join(str(version) for version in unknown)
                )
            for migration in migrations:
                recorded = applied.get(migration.version)
                if recorded is not None:
                    if recorded != (migration.name, migration.checksum):
                        raise RuntimeError(
                            f"PostgreSQL migration {migration.version:04d} "
                            "does not match its recorded name/checksum. "
                            "Never edit an applied migration."
                        )
                    continue
                with connection.transaction():
                    body = migration_execution_body(migration)
                    if body:
                        connection.execute(body)
                    connection.execute(
                        """
                        INSERT INTO postgresql_schema_migrations (
                            version, name, checksum
                        ) VALUES (%s, %s, %s)
                        """,
                        (migration.version, migration.name, migration.checksum),
                    )
        finally:
            connection.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_ID,))
    return migrations[-1].version if migrations else 0
