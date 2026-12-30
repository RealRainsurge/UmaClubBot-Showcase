"""One-time, reconciliation-first SQLite to PostgreSQL cutover."""

import hashlib
import json
import math
import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path

from .postgres_migrations import apply_postgresql_migrations


IGNORED_SOURCE_TABLES = {"schema_migrations"}
IGNORED_TARGET_TABLES = {
    "postgresql_schema_migrations",
    "sqlite_postgresql_cutovers",
}
CUTOVER_ADVISORY_LOCK_ID = 5_142_027_032
JSON_TYPES = {"json", "jsonb"}
TIMESTAMP_TYPES = {"timestamp with time zone", "timestamp without time zone"}
TOLERATED_TARGET_COLUMNS = {
    "ura_report_delivery_claims": {
        "channel_id",
        "message_id",
        "delivered_at",
    },
}


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_sidecars(path):
    path = Path(path)
    return tuple(
        candidate
        for candidate in (
            path.with_name(path.name + "-wal"),
            path.with_name(path.name + "-shm"),
        )
        if candidate.exists()
    )


def _require_self_contained_source(path):
    sidecars = _source_sidecars(path)
    if sidecars:
        raise RuntimeError(
            "SQLite cutover source has WAL/shared-memory sidecars. Restore a "
            "verified backup to a clean private path before importing."
        )


def _quote_sqlite(value):
    return '"' + str(value).replace('"', '""') + '"'


def _source_connection(path):
    connection = sqlite3.connect(
        f"file:{Path(path).resolve()}?mode=ro&immutable=1",
        uri=True,
        timeout=30,
    )
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA foreign_keys = ON")
    except BaseException:
        connection.close()
        raise
    return connection


def validate_sqlite_source(path):
    with closing(_source_connection(path)) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {integrity}")
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                f"SQLite source has {len(violations)} foreign-key violation(s)."
            )
        row = connection.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()
        if row is None or row[0] is None:
            raise RuntimeError("SQLite source has no migration version.")
        return int(row[0])


def _source_tables(connection):
    return tuple(
        row[0]
        for row in connection.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()
        if row[0] not in IGNORED_SOURCE_TABLES
    )


def _target_tables(connection):
    return tuple(
        row[0]
        for row in connection.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """
        ).fetchall()
        if row[0] not in IGNORED_TARGET_TABLES
    )


def _target_columns(connection, table):
    return tuple(
        {
            "name": row[0],
            "data_type": row[1],
            "udt_name": row[2],
            "identity": row[3] == "YES",
        }
        for row in connection.execute(
            """
            SELECT column_name, data_type, udt_name, is_identity
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
            ORDER BY ordinal_position
            """,
            (table,),
        ).fetchall()
    )


def _source_columns(connection, table):
    quoted = _quote_sqlite(table)
    return tuple(
        row[1] for row in connection.execute(f"PRAGMA table_info({quoted})")
    )


def _table_order(connection, tables):
    table_set = set(tables)
    dependencies = {table: set() for table in tables}
    rows = connection.execute(
        """
        SELECT child.relname, parent.relname
        FROM pg_constraint AS constraint_row
        JOIN pg_class AS child ON child.oid = constraint_row.conrelid
        JOIN pg_namespace AS child_ns ON child_ns.oid = child.relnamespace
        JOIN pg_class AS parent ON parent.oid = constraint_row.confrelid
        JOIN pg_namespace AS parent_ns ON parent_ns.oid = parent.relnamespace
        WHERE constraint_row.contype = 'f'
          AND child_ns.nspname = 'public'
          AND parent_ns.nspname = 'public'
        """
    ).fetchall()
    for child, parent in rows:
        if child in table_set and parent in table_set and child != parent:
            dependencies[child].add(parent)
    ordered = []
    remaining = set(tables)
    while remaining:
        ready = sorted(
            table for table in remaining if not (dependencies[table] & remaining)
        )
        if not ready:
            raise RuntimeError(
                "PostgreSQL foreign-key dependency cycle: "
                + ", ".join(sorted(remaining))
            )
        ordered.extend(ready)
        remaining.difference_update(ready)
    return tuple(ordered)


def _parse_datetime(value):
    if isinstance(value, datetime):
        return value
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _adapt_value(value, column):
    if value is None:
        return None
    data_type = column["data_type"]
    if data_type in JSON_TYPES:
        from psycopg.types.json import Jsonb

        payload = json.loads(value) if isinstance(value, str) else value
        return Jsonb(payload)
    if data_type in TIMESTAMP_TYPES:
        return _parse_datetime(value)
    if data_type == "date":
        return value if isinstance(value, date) else date.fromisoformat(str(value))
    if data_type == "boolean":
        return bool(value)
    return value


def _canonical_value(value, column):
    if value is None:
        return None
    data_type = column["data_type"]
    if data_type in JSON_TYPES:
        return json.loads(value) if isinstance(value, str) else value
    if data_type in TIMESTAMP_TYPES:
        parsed = _parse_datetime(value).astimezone(timezone.utc)
        return {"datetime": parsed.isoformat()}
    if data_type == "date":
        return {"date": value.isoformat() if hasattr(value, "isoformat") else str(value)}
    if isinstance(value, memoryview):
        value = bytes(value)
    if isinstance(value, bytes):
        return {"bytes_hex": value.hex()}
    if isinstance(value, Decimal):
        return {"decimal": str(value)}
    if isinstance(value, float):
        if not math.isfinite(value):
            return {"float": str(value)}
        return {"float": repr(value)}
    if isinstance(value, bool):
        return int(value)
    return value


def _rows_digest(rows, columns):
    encoded = [
        json.dumps(
            [_canonical_value(value, column) for value, column in zip(row, columns)],
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        for row in rows
    ]
    encoded.sort()
    digest = hashlib.sha256()
    for row in encoded:
        digest.update(row.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _critical_totals(source, target):
    queries = {
        "players": "SELECT COUNT(*) FROM players",
        "player_balance_sum": "SELECT COALESCE(SUM(carats), 0) FROM players",
        "carat_transactions": "SELECT COUNT(*) FROM carat_transactions",
        "carat_transaction_sum": (
            "SELECT COALESCE(SUM(amount), 0) FROM carat_transactions"
        ),
        "trainee_inventory": "SELECT COUNT(*) FROM trainee_inventory",
        "support_inventory": "SELECT COUNT(*) FROM support_inventory",
        "items": "SELECT COUNT(*) FROM items",
        "player_titles": "SELECT COUNT(*) FROM player_titles",
        "trainer_links": "SELECT COUNT(*) FROM trainer_links",
        "club_memberships": "SELECT COUNT(*) FROM club_memberships",
        "races": "SELECT COUNT(*) FROM races",
    }
    source_totals = {
        key: int(source.execute(query).fetchone()[0]) for key, query in queries.items()
    }
    target_totals = {
        key: int(target.execute(query).fetchone()[0]) for key, query in queries.items()
    }
    if source_totals != target_totals:
        raise RuntimeError("Critical SQLite/PostgreSQL totals do not match.")
    return source_totals


def _require_empty_target(connection, tables):
    nonempty = []
    from psycopg import sql

    for table in tables:
        row = connection.execute(
            sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table))
        ).fetchone()
        if int(row[0]):
            nonempty.append(f"{table} ({int(row[0])})")
    if nonempty:
        raise RuntimeError(
            "PostgreSQL target is not empty; refusing cutover: "
            + ", ".join(nonempty)
        )


def migrate_sqlite_to_postgresql(
    source_path,
    database_url,
    *,
    expected_source_sha256,
):
    """Import into an empty migrated target or roll everything back."""
    source_path = Path(source_path).resolve()
    _require_self_contained_source(source_path)
    source_digest = sha256_file(source_path)
    if source_digest != str(expected_source_sha256).lower():
        raise RuntimeError("SQLite source checksum does not match the approved value.")
    source_version = validate_sqlite_source(source_path)
    target_version = apply_postgresql_migrations(database_url)

    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb

    source = _source_connection(source_path)
    try:
        target = psycopg.connect(database_url)
    except BaseException:
        source.close()
        raise
    try:
        source.execute("BEGIN")
        target.execute("SELECT pg_advisory_xact_lock(%s)", (CUTOVER_ADVISORY_LOCK_ID,))
        source_tables = _source_tables(source)
        target_tables = _target_tables(target)
        missing = sorted(set(source_tables) - set(target_tables))
        unexpected = sorted(set(target_tables) - set(source_tables))
        if missing or unexpected:
            raise RuntimeError(
                "SQLite/PostgreSQL table contract differs. "
                f"Missing target tables: {missing}; unexpected target tables: {unexpected}."
            )
        _require_empty_target(target, target_tables)
        table_reports = {}
        for table in _table_order(target, source_tables):
            source_columns = _source_columns(source, table)
            target_columns = _target_columns(target, table)
            target_names = tuple(column["name"] for column in target_columns)
            missing_columns = set(source_columns) - set(target_names)
            extra_columns = set(target_names) - set(source_columns)
            tolerated_extras = TOLERATED_TARGET_COLUMNS.get(table, set())
            if missing_columns or extra_columns - tolerated_extras:
                raise RuntimeError(
                    f"Column contract differs for {table}: "
                    f"SQLite={source_columns}, PostgreSQL={target_names}"
                )
            target_by_name = {
                column["name"]: column for column in target_columns
            }
            import_columns = tuple(
                target_by_name[name] for name in source_columns
            )
            quoted = _quote_sqlite(table)
            source_rows = source.execute(f"SELECT * FROM {quoted}").fetchall()
            if source_rows:
                placeholders = sql.SQL(", ").join(
                    sql.Placeholder() for _ in import_columns
                )
                identity = any(column["identity"] for column in import_columns)
                insert = sql.SQL("INSERT INTO {} ({}) {} VALUES ({})").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(
                        sql.Identifier(column["name"]) for column in import_columns
                    ),
                    sql.SQL("OVERRIDING SYSTEM VALUE") if identity else sql.SQL(""),
                    placeholders,
                )
                adapted_rows = [
                    tuple(
                        _adapt_value(value, column)
                        for value, column in zip(row, import_columns)
                    )
                    for row in source_rows
                ]
                with target.cursor() as cursor:
                    cursor.executemany(insert, adapted_rows)
            target_rows = target.execute(
                sql.SQL("SELECT {} FROM {}").format(
                    sql.SQL(", ").join(
                        sql.Identifier(column["name"])
                        for column in import_columns
                    ),
                    sql.Identifier(table),
                )
            ).fetchall()
            source_rows_digest = _rows_digest(source_rows, import_columns)
            target_rows_digest = _rows_digest(target_rows, import_columns)
            if len(source_rows) != len(target_rows) or source_rows_digest != target_rows_digest:
                raise RuntimeError(f"Reconciliation failed for table {table}.")
            table_reports[table] = {
                "row_count": len(source_rows),
                "rows_sha256": source_rows_digest,
            }

        for table in source_tables:
            for column in _target_columns(target, table):
                if not column["identity"]:
                    continue
                identifier = column["name"]
                target.execute(
                    sql.SQL(
                        "SELECT setval(pg_get_serial_sequence(%s, %s), "
                        "COALESCE(MAX({}), 1), MAX({}) IS NOT NULL) FROM {}"
                    ).format(
                        sql.Identifier(identifier),
                        sql.Identifier(identifier),
                        sql.Identifier(table),
                    ),
                    (table, identifier),
                )

        totals = _critical_totals(source, target)
        cutover_id = uuid.uuid4().hex
        report = {
            "format": 1,
            "cutover_id": cutover_id,
            "source_database_sha256": source_digest,
            "source_schema_version": source_version,
            "target_schema_version": target_version,
            "table_count": len(table_reports),
            "tables": table_reports,
            "critical_totals": totals,
            "reconciled_at": datetime.now(timezone.utc).isoformat(),
        }
        _require_self_contained_source(source_path)
        if sha256_file(source_path) != source_digest:
            raise RuntimeError("SQLite source changed during the cutover window.")
        target.execute(
            """
            INSERT INTO sqlite_postgresql_cutovers (
                cutover_id, source_database_sha256, source_schema_version,
                target_schema_version, reconciliation_json
            ) VALUES (%s, %s, %s, %s, %s)
            """,
            (
                cutover_id,
                source_digest,
                source_version,
                target_version,
                Jsonb(report),
            ),
        )
        target.commit()
        return report
    except Exception:
        target.rollback()
        raise
    finally:
        try:
            source.close()
        finally:
            target.close()
