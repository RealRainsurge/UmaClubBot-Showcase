"""Small SQLite-compatible facade over psycopg for the existing game code."""

import json
import re
from collections.abc import Mapping
from datetime import date, datetime, time


IDENTITY_COLUMNS = {
    "carat_transactions": "transaction_id",
    "daily_claims": "claim_id",
    "challenges": "challenge_id",
    "races": "race_id",
    "star_piece_transactions": "transaction_id",
    "gacha_pull_history": "pull_id",
    "clubs": "club_id",
    "guild_installations": "installation_id",
    "trainer_links": "link_id",
    "club_memberships": "membership_id",
    "club_membership_events": "membership_event_id",
    "club_snapshots": "snapshot_id",
    "club_discipline_records": "discipline_id",
    "club_ownership_verifications": "verification_id",
    "club_audit_log": "audit_id",
    "club_reward_entitlements": "entitlement_id",
    "club_pending_historical_rewards": "pending_reward_id",
    "ura_series": "series_id",
    "club_verification_applications": "application_id",
    "club_verification_attempts": "attempt_id",
    "club_ownership_reviews": "review_id",
}

REPLACE_CONFLICT_COLUMNS = {
    "raid_rotation": "week_key",
    "world_boss_rotation": "month_key",
    "daily_legend_rotation": "legend_date",
}

INSERT_TABLE = re.compile(
    r"^\s*INSERT\s+(?:OR\s+(?:IGNORE|REPLACE)\s+)?INTO\s+([a-z_][a-z0-9_]*)",
    re.IGNORECASE,
)
INSERT_COLUMNS = re.compile(
    r"^\s*INSERT\s+(?:OR\s+(?:IGNORE|REPLACE)\s+)?INTO\s+"
    r"([a-z_][a-z0-9_]*)\s*\(([^)]+)\)",
    re.IGNORECASE | re.DOTALL,
)


class HybridRow(Mapping):
    """Row supporting both sqlite-style integer and named access."""

    def __init__(self, names, values):
        self._names = tuple(names)
        self._values = tuple(_normalize_value(value) for value in values)
        self._lookup = dict(zip(self._names, self._values))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._lookup[key]

    def __iter__(self):
        return iter(self._names)

    def __len__(self):
        return len(self._names)

    def keys(self):
        return self._names


def _normalize_value(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, memoryview):
        return bytes(value)
    return value


def _replace_placeholders(sql):
    """Translate qmark parameters while preserving quoted text/comments."""
    output = []
    index = 0
    quote = None
    line_comment = False
    block_comment = False
    while index < len(sql):
        char = sql[index]
        following = sql[index + 1] if index + 1 < len(sql) else ""
        if line_comment:
            output.append(char)
            if char == "\n":
                line_comment = False
            index += 1
            continue
        if block_comment:
            output.append(char)
            if char == "*" and following == "/":
                output.append(following)
                index += 2
                block_comment = False
            else:
                index += 1
            continue
        if quote:
            output.append(char)
            if char == quote:
                if following == quote:
                    output.append(following)
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if char == "-" and following == "-":
            output.extend((char, following))
            index += 2
            line_comment = True
            continue
        if char == "/" and following == "*":
            output.extend((char, following))
            index += 2
            block_comment = True
            continue
        if char in {"'", '"'}:
            quote = char
            output.append(char)
        elif char == "?":
            output.append("%s")
        else:
            output.append(char)
        index += 1
    return "".join(output)


def _before_semicolon(sql, addition):
    stripped = sql.rstrip()
    if stripped.endswith(";"):
        return stripped[:-1].rstrip() + addition + ";"
    return stripped + addition


def translate_sql(sql):
    """Translate the deliberately small SQLite dialect used at runtime."""
    translated = str(sql)
    replace_match = re.match(r"^\s*INSERT\s+OR\s+REPLACE\b", translated, re.I)
    ignore_match = re.match(r"^\s*INSERT\s+OR\s+IGNORE\b", translated, re.I)
    if replace_match:
        columns_match = INSERT_COLUMNS.match(translated)
        if columns_match is None:
            raise RuntimeError("Unsupported INSERT OR REPLACE statement.")
        table = columns_match.group(1).lower()
        conflict_column = REPLACE_CONFLICT_COLUMNS.get(table)
        if conflict_column is None:
            raise RuntimeError(f"No PostgreSQL replacement rule for {table}.")
        columns = [part.strip() for part in columns_match.group(2).split(",")]
        assignments = ", ".join(
            f"{column} = EXCLUDED.{column}"
            for column in columns
            if column.lower() != conflict_column
        )
        translated = re.sub(
            r"^(\s*)INSERT\s+OR\s+REPLACE\b",
            r"\1INSERT",
            translated,
            count=1,
            flags=re.I,
        )
        translated = _before_semicolon(
            translated,
            f" ON CONFLICT ({conflict_column}) DO UPDATE SET {assignments}",
        )
    elif ignore_match:
        translated = re.sub(
            r"^(\s*)INSERT\s+OR\s+IGNORE\b",
            r"\1INSERT",
            translated,
            count=1,
            flags=re.I,
        )
        translated = _before_semicolon(translated, " ON CONFLICT DO NOTHING")
    translated = re.sub(
        r"\bCOLLATE\s+NOCASE\b",
        'COLLATE "C"',
        translated,
        flags=re.I,
    )
    translated = re.sub(
        r"(\bSET\s+[a-z_][a-z0-9_]*\s*=\s*)MAX\s*\(",
        r"\1GREATEST(",
        translated,
        flags=re.I,
    )
    return _replace_placeholders(translated)


class PostgreSQLCursor:
    def __init__(self, connection):
        self._connection = connection
        self._cursor = connection._raw.cursor()
        self.lastrowid = None

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def execute(self, sql, parameters=()):
        translated = translate_sql(sql)
        match = INSERT_TABLE.match(str(sql))
        identity_column = None
        if match and " RETURNING " not in translated.upper():
            table = match.group(1).lower()
            identity_column = IDENTITY_COLUMNS.get(table)
            if identity_column:
                translated = _before_semicolon(
                    translated,
                    f" RETURNING {identity_column}",
                )
        self._cursor.execute(translated, tuple(parameters or ()))
        if identity_column:
            row = self._cursor.fetchone()
            self.lastrowid = None if row is None else int(row[0])
        return self

    def executemany(self, sql, parameter_rows):
        self._cursor.executemany(translate_sql(sql), parameter_rows)
        return self

    def _names(self):
        return [column.name for column in (self._cursor.description or ())]

    def fetchone(self):
        row = self._cursor.fetchone()
        return None if row is None else HybridRow(self._names(), row)

    def fetchall(self):
        names = self._names()
        return [HybridRow(names, row) for row in self._cursor.fetchall()]

    def __iter__(self):
        names = self._names()
        for row in self._cursor:
            yield HybridRow(names, row)


class PostgreSQLConnection:
    def __init__(self, raw_connection):
        self._raw = raw_connection
        self.row_factory = HybridRow

    def execute(self, sql, parameters=()):
        return PostgreSQLCursor(self).execute(sql, parameters)

    def executemany(self, sql, parameter_rows):
        return PostgreSQLCursor(self).executemany(sql, parameter_rows)

    def executescript(self, sql):
        self._raw.execute(translate_sql(sql))

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        self._raw.close()

    def transaction(self):
        return self._raw.transaction()


def connect_postgresql(database_url):
    try:
        import psycopg
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise RuntimeError(
            "PostgreSQL support requires psycopg. Install requirements.lock."
        ) from exc
    raw = psycopg.connect(
        database_url,
        connect_timeout=10,
        options="-c timezone=UTC -c lock_timeout=10000 -c statement_timeout=30000",
    )
    return PostgreSQLConnection(raw)
