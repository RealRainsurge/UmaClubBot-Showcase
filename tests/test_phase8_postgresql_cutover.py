import tempfile
import unittest
from datetime import timezone
from pathlib import Path

from Game.postgresql_cutover import (
    _canonical_value,
    _require_self_contained_source,
    _table_order,
)


class FakeRows:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, foreign_keys):
        self.foreign_keys = foreign_keys

    def execute(self, _query):
        return FakeRows(self.foreign_keys)


class PostgreSQLCutoverTests(unittest.TestCase):
    def test_dependency_order_places_parents_first(self):
        connection = FakeConnection(
            [("child", "parent"), ("grandchild", "child")]
        )
        self.assertEqual(
            ("parent", "child", "grandchild"),
            _table_order(connection, ("grandchild", "parent", "child")),
        )

    def test_dependency_cycle_is_rejected(self):
        connection = FakeConnection([("one", "two"), ("two", "one")])
        with self.assertRaisesRegex(RuntimeError, "dependency cycle"):
            _table_order(connection, ("one", "two"))

    def test_timestamp_canonicalization_is_utc(self):
        column = {"data_type": "timestamp with time zone"}
        result = _canonical_value("2026-08-11T07:00:00+07:00", column)
        self.assertEqual("2026-08-11T00:00:00+00:00", result["datetime"])

    def test_active_sqlite_sidecars_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source.db"
            source.write_bytes(b"source")
            source.with_name(source.name + "-wal").write_bytes(b"active")
            with self.assertRaisesRegex(RuntimeError, "WAL/shared-memory"):
                _require_self_contained_source(source)


if __name__ == "__main__":
    unittest.main()
