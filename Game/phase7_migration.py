"""Audited Example Club snapshot backup and reconciliation for Phase 7."""

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import database
from .legacy_club_import import (
    import_legacy_state,
    inspect_legacy_state,
    require_legacy_state_imported,
)
from .migrations import apply_schema_migrations


PHASE7_MIGRATION_KEY = "phase7_example_club_snapshot_v1"
PHASE7_CLUB_ID = 1
PHASE7_BINDING = {
    "circle_id": "800001084",
    "club_name": "Example Club",
    "leader_viewer_id": "800001832",
    "guild_id": "800000991",
    "verified_owner_discord_id": "800002793",
    "officer_role_id": "800001721",
    "member_role_id": "800001619",
    "bot_channel_id": "800001607",
    "weekly_channel_id": "800001939",
    "monthly_channel_id": "800002061",
    "member_status_channel_id": "800002685",
    "ura_league_channel_id": "800002332",
}

MIGRATION_METADATA_TABLES = {
    "schema_migrations",
    "club_snapshot_migrations",
    "club_audit_log",
}
INTENTIONAL_CONFIGURATION_TABLES = {"guild_installations"}
PROTECTED_EXCLUSIONS = MIGRATION_METADATA_TABLES | INTENTIONAL_CONFIGURATION_TABLES
SNAPSHOT_EXCLUDED_DIRECTORIES = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "private_runtime",
}


def utc_now_string():
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_hash(value):
    payload = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _serializable(value):
    if isinstance(value, bytes):
        return {"bytes_hex": value.hex()}
    if isinstance(value, float):
        return {"float": repr(value)}
    return value


def _quote_identifier(value):
    return '"' + str(value).replace('"', '""') + '"'


def database_inventory(database_path, *, excluded_tables=()):
    """Return deterministic row counts and digests without exposing row data."""
    path = Path(database_path).resolve()
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    try:
        table_names = [
            row[0]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            ).fetchall()
            if row[0] not in set(excluded_tables)
        ]
        tables = {}
        for table_name in table_names:
            quoted = _quote_identifier(table_name)
            columns = [
                row[1]
                for row in connection.execute(
                    f"PRAGMA table_info({quoted})"
                ).fetchall()
            ]
            encoded_rows = []
            for row in connection.execute(f"SELECT * FROM {quoted}").fetchall():
                encoded_rows.append(
                    json.dumps(
                        [_serializable(value) for value in row],
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    )
                )
            encoded_rows.sort()
            tables[table_name] = {
                "columns": columns,
                "row_count": len(encoded_rows),
                "rows_sha256": _canonical_hash(encoded_rows),
            }
        return {
            "tables": tables,
            "fingerprint": _canonical_hash(tables),
            "totals": _database_totals(connection),
        }
    finally:
        connection.close()


def _database_totals(connection):
    def scalar(query):
        return connection.execute(query).fetchone()[0]

    totals = {
        "players": int(scalar("SELECT COUNT(*) FROM players")),
        "player_balance_sum": int(
            scalar("SELECT COALESCE(SUM(carats), 0) FROM players")
        ),
        "carat_transactions": int(
            scalar("SELECT COUNT(*) FROM carat_transactions")
        ),
        "carat_transaction_sum": int(
            scalar("SELECT COALESCE(SUM(amount), 0) FROM carat_transactions")
        ),
    }
    for table_name in (
        "trainer_links",
        "trainee_inventory",
        "support_inventory",
        "trainee_star_pieces",
        "star_piece_transactions",
        "items",
        "teams",
        "support_decks",
        "player_titles",
        "raid_first_clears",
        "world_boss_first_clears",
        "daily_legend_progress",
        "races",
        "club_memberships",
        "club_reports",
        "club_snapshots",
        "club_strike_state",
        "ura_seasons",
        "ura_participants",
        "ura_games",
        "ura_series",
        "ura_reports",
        "ura_rewards",
    ):
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone()
        if exists is not None:
            totals[table_name] = int(
                scalar(f"SELECT COUNT(*) FROM {_quote_identifier(table_name)}")
            )
    return totals


def validate_database_health(database_path):
    path = Path(database_path).resolve()
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {integrity}")
        foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_keys:
            raise RuntimeError(
                f"SQLite foreign-key check found {len(foreign_keys)} violation(s)."
            )
        return {"integrity_check": "ok", "foreign_key_violations": 0}
    finally:
        connection.close()


def _installation_row(connection):
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        """
        SELECT
            clubs.club_id,
            clubs.circle_id,
            clubs.club_name,
            clubs.leader_viewer_id,
            clubs.status AS club_status,
            guild_installations.installation_id,
            guild_installations.guild_id,
            guild_installations.verified_owner_discord_id,
            guild_installations.officer_role_id,
            guild_installations.member_role_id,
            guild_installations.bot_channel_id,
            guild_installations.weekly_channel_id,
            guild_installations.monthly_channel_id,
            guild_installations.member_status_channel_id,
            guild_installations.ura_league_channel_id,
            guild_installations.status AS installation_status,
            guild_installations.verified_at
        FROM clubs
        JOIN guild_installations
          ON guild_installations.club_id = clubs.club_id
        WHERE clubs.club_id = ?
        """,
        (PHASE7_CLUB_ID,),
    ).fetchone()
    if row is None:
        raise RuntimeError("Example Club club/install records are missing.")
    return dict(row)


def validate_example_club_binding(connection, *, allow_missing_member_role=False):
    row = _installation_row(connection)
    if int(row["club_id"]) != PHASE7_CLUB_ID:
        raise RuntimeError("Example Club is not assigned to legacy club_id 1.")
    for key, expected in PHASE7_BINDING.items():
        actual = row.get(key)
        if key == "member_role_id" and allow_missing_member_role and actual is None:
            continue
        if str(actual) != str(expected):
            raise RuntimeError(
                f"Example Club binding mismatch for {key}: expected {expected}, "
                f"found {actual}."
            )
    if row["club_status"] != "active":
        raise RuntimeError("Example Club's club record is not active.")
    if row["installation_status"] != "active":
        raise RuntimeError("Example Club's Discord installation is not active.")
    if not row["verified_at"]:
        raise RuntimeError("Example Club's Discord installation is not verified.")
    return row


def _snapshot_json_files(source_root):
    root = Path(source_root).resolve()
    for path in sorted(root.rglob("*.json")):
        relative = path.relative_to(root)
        if any(part in SNAPSHOT_EXCLUDED_DIRECTORIES for part in relative.parts):
            continue
        if path.is_file() and not path.is_symlink():
            yield path, relative


def _online_database_backup(source_path, target_path):
    with (
        closing(sqlite3.connect(
            f"file:{Path(source_path).resolve()}?mode=ro",
            uri=True,
            timeout=30,
        )) as source,
        closing(sqlite3.connect(target_path)) as target,
    ):
        source.backup(target)
        target.commit()


def create_snapshot(source_root, backup_parent, *, snapshot_name=None):
    """Create an unsealed backup containing a consistent DB and all JSON."""
    source_root = Path(source_root).resolve()
    database_path = source_root / "game_data.db"
    if not database_path.is_file():
        raise FileNotFoundError(database_path)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = snapshot_name or f"UmaClubBot_Phase7_{timestamp}"
    backup_dir = Path(backup_parent).resolve() / name
    if backup_dir.exists():
        raise FileExistsError(backup_dir)
    snapshot_root = backup_dir / "snapshot"
    snapshot_root.mkdir(parents=True, mode=0o700)

    target_database = snapshot_root / "game_data.db"
    _online_database_backup(database_path, target_database)
    files = [
        {
            "path": "game_data.db",
            "bytes": target_database.stat().st_size,
            "sha256": sha256_file(target_database),
            "copy_method": "sqlite_online_backup",
        }
    ]
    for source, relative in _snapshot_json_files(source_root):
        target = snapshot_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        before = sha256_file(source)
        shutil.copy2(source, target)
        after = sha256_file(source)
        copied = sha256_file(target)
        if before != after or after != copied:
            raise RuntimeError(f"JSON changed while it was copied: {relative}")
        files.append(
            {
                "path": relative.as_posix(),
                "bytes": target.stat().st_size,
                "sha256": copied,
                "copy_method": "exact_copy",
            }
        )

    manifest = {
        "format": 1,
        "phase": 7,
        "created_at": utc_now_string(),
        "source_root": str(source_root),
        "files": files,
        "database_inventory": database_inventory(target_database),
        "database_health": validate_database_health(target_database),
        "protected_database_inventory": database_inventory(
            target_database,
            excluded_tables=PROTECTED_EXCLUSIONS,
        ),
        "expected_binding": PHASE7_BINDING,
    }
    manifest["manifest_sha256"] = _canonical_hash(manifest)
    manifest_path = backup_dir / "phase7_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return backup_dir


def verify_snapshot(backup_dir):
    backup_dir = Path(backup_dir).resolve()
    manifest_path = backup_dir / "phase7_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_manifest_digest = manifest.pop("manifest_sha256")
    actual_manifest_digest = _canonical_hash(manifest)
    manifest["manifest_sha256"] = expected_manifest_digest
    if actual_manifest_digest != expected_manifest_digest:
        raise RuntimeError("The Phase 7 manifest checksum does not match.")

    snapshot_root = backup_dir / "snapshot"
    for entry in manifest["files"]:
        path = snapshot_root / entry["path"]
        if not path.is_file():
            raise RuntimeError(f"Snapshot file is missing: {entry['path']}")
        if path.stat().st_size != int(entry["bytes"]):
            raise RuntimeError(f"Snapshot file size changed: {entry['path']}")
        if sha256_file(path) != entry["sha256"]:
            raise RuntimeError(f"Snapshot checksum changed: {entry['path']}")

    current = database_inventory(snapshot_root / "game_data.db")
    if current != manifest["database_inventory"]:
        raise RuntimeError("The backed-up database inventory no longer matches.")
    health = validate_database_health(snapshot_root / "game_data.db")
    if health != manifest["database_health"]:
        raise RuntimeError("The backed-up database health check no longer matches.")
    return manifest


@contextmanager
def _database_path(database_path):
    previous = database.DATABASE_PATH
    database.DATABASE_PATH = str(Path(database_path).resolve())
    try:
        yield
    finally:
        database.DATABASE_PATH = previous


def _assert_unchanged(before, after, ignored_tables):
    ignored = set(ignored_tables)
    before_tables = before["tables"]
    after_tables = after["tables"]
    names = (set(before_tables) | set(after_tables)) - ignored
    differences = [
        name for name in sorted(names) if before_tables.get(name) != after_tables.get(name)
    ]
    if differences:
        raise RuntimeError(
            "Phase 7 changed protected database tables: "
            + ", ".join(differences)
        )


def _configuration_difference(before, after):
    ignored = {"member_role_id", "updated_at"}
    changed = {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in sorted(set(before) | set(after))
        if before.get(key) != after.get(key)
    }
    unexpected = sorted(set(changed) - ignored)
    if unexpected:
        raise RuntimeError(
            "Unexpected Example Club configuration changes: " + ", ".join(unexpected)
        )
    return changed


def reconcile_database(
    database_path,
    legacy_root,
    *,
    source_database_sha256,
    source_manifest_sha256,
):
    """Apply and prove the narrowly scoped Phase 7 reconciliation."""
    database_path = Path(database_path).resolve()
    before_all = database_inventory(database_path)
    before_protected = database_inventory(
        database_path,
        excluded_tables=PROTECTED_EXCLUSIONS,
    )
    with _database_path(database_path):
        connection = database.connect_database()
        try:
            before_binding = validate_example_club_binding(
                connection,
                allow_missing_member_role=True,
            )
        finally:
            connection.close()

        legacy_preview = import_legacy_state(legacy_root, PHASE7_CLUB_ID, dry_run=True)
        if legacy_preview["pending"]:
            raise RuntimeError(
                "Phase 7 found legacy JSON that Phase 4 never imported: "
                + ", ".join(
                    name
                    for name, _path, _digest in inspect_legacy_state(legacy_root)
                    if name not in legacy_preview.get("imported", [])
                )
            )
        require_legacy_state_imported(legacy_root, PHASE7_CLUB_ID)

        connection = database.connect_database()
        try:
            apply_schema_migrations(connection)
            existing = connection.execute(
                """
                SELECT protected_fingerprint
                FROM club_snapshot_migrations
                WHERE migration_key = ?
                """,
                (PHASE7_MIGRATION_KEY,),
            ).fetchone()
            member_role_changed = before_binding["member_role_id"] is None
            if existing is None:
                now = utc_now_string()
                connection.execute("BEGIN IMMEDIATE")
                if member_role_changed:
                    connection.execute(
                        """
                        UPDATE guild_installations
                        SET member_role_id = ?, updated_at = ?
                        WHERE club_id = ? AND member_role_id IS NULL
                        """,
                        (
                            PHASE7_BINDING["member_role_id"],
                            now,
                            PHASE7_CLUB_ID,
                        ),
                    )
                after_binding = validate_example_club_binding(connection)
                configuration_changes = _configuration_difference(
                    before_binding,
                    after_binding,
                )
                summary = {
                    "club_id": PHASE7_CLUB_ID,
                    "circle_id": PHASE7_BINDING["circle_id"],
                    "legacy_sources": legacy_preview["found"],
                    "legacy_sources_pending": 0,
                    "member_role_corrected": member_role_changed,
                    "database_totals": before_all["totals"],
                    "configuration_changes": configuration_changes,
                }
                connection.execute(
                    """
                    INSERT INTO club_snapshot_migrations (
                        migration_key, club_id, source_database_sha256,
                        source_manifest_sha256, protected_fingerprint,
                        summary_json, applied_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        PHASE7_MIGRATION_KEY,
                        PHASE7_CLUB_ID,
                        str(source_database_sha256),
                        str(source_manifest_sha256),
                        before_protected["fingerprint"],
                        json.dumps(summary, sort_keys=True),
                        now,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO club_audit_log (
                        club_id, installation_id, actor_discord_id,
                        event_type, target_type, target_id, details_json,
                        created_at
                    )
                    SELECT ?, installation_id, ?, 'phase7_snapshot_reconciled',
                           'club', ?, ?, ?
                    FROM guild_installations
                    WHERE club_id = ?
                    """,
                    (
                        PHASE7_CLUB_ID,
                        PHASE7_BINDING["verified_owner_discord_id"],
                        str(PHASE7_CLUB_ID),
                        json.dumps(
                            {
                                "migration_key": PHASE7_MIGRATION_KEY,
                                "member_role_corrected": member_role_changed,
                            },
                            sort_keys=True,
                        ),
                        now,
                        PHASE7_CLUB_ID,
                    ),
                )
                connection.commit()
                status = "applied"
            else:
                validate_example_club_binding(connection)
                if existing[0] != before_protected["fingerprint"]:
                    raise RuntimeError(
                        "The existing Phase 7 receipt does not match the "
                        "current protected database fingerprint."
                    )
                configuration_changes = {}
                member_role_changed = False
                status = "already_applied"
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    after_all = database_inventory(database_path)
    after_protected = database_inventory(
        database_path,
        excluded_tables=PROTECTED_EXCLUSIONS,
    )
    _assert_unchanged(before_all, after_all, PROTECTED_EXCLUSIONS)
    if after_protected["fingerprint"] != before_protected["fingerprint"]:
        raise RuntimeError("The Phase 7 protected fingerprint changed.")
    if after_all["totals"] != before_all["totals"]:
        raise RuntimeError("Phase 7 changed a protected count or economy total.")
    validate_database_health(database_path)
    return {
        "status": status,
        "protected_fingerprint": after_protected["fingerprint"],
        "totals": after_all["totals"],
        "legacy_sources": legacy_preview["found"],
        "member_role_corrected": member_role_changed,
        "configuration_changes": configuration_changes,
    }


def rehearse_snapshot(backup_dir):
    manifest = verify_snapshot(backup_dir)
    snapshot_root = Path(backup_dir).resolve() / "snapshot"
    with tempfile.TemporaryDirectory(prefix="umaclubbot_phase7_") as temp_dir:
        rehearsal_database = Path(temp_dir) / "game_data.db"
        shutil.copy2(snapshot_root / "game_data.db", rehearsal_database)
        result = reconcile_database(
            rehearsal_database,
            snapshot_root,
            source_database_sha256=manifest["files"][0]["sha256"],
            source_manifest_sha256=manifest["manifest_sha256"],
        )
        second = reconcile_database(
            rehearsal_database,
            snapshot_root,
            source_database_sha256=manifest["files"][0]["sha256"],
            source_manifest_sha256=manifest["manifest_sha256"],
        )
        if second["status"] != "already_applied":
            raise RuntimeError("The Phase 7 reconciliation is not idempotent.")
        result["repeat_status"] = second["status"]
        return result


def apply_snapshot_to_source(source_root, backup_dir):
    """Apply only after a fresh backup and stopped-bot maintenance check."""
    source_root = Path(source_root).resolve()
    manifest = verify_snapshot(backup_dir)
    source_database = source_root / "game_data.db"
    source_inventory = database_inventory(source_database)
    if source_inventory != manifest["database_inventory"]:
        raise RuntimeError(
            "Live database changed after the backup; refusing Phase 7 apply."
        )
    snapshot_root = Path(backup_dir).resolve() / "snapshot"
    for entry in manifest["files"]:
        if entry["path"] == "game_data.db":
            continue
        live_path = source_root / entry["path"]
        if not live_path.is_file() or sha256_file(live_path) != entry["sha256"]:
            raise RuntimeError(
                f"Live JSON changed after the backup: {entry['path']}"
            )
    return reconcile_database(
        source_database,
        source_root,
        source_database_sha256=manifest["files"][0]["sha256"],
        source_manifest_sha256=manifest["manifest_sha256"],
    )


def seal_snapshot(backup_dir):
    """Make the backup tree read-only after verification and rehearsal."""
    backup_dir = Path(backup_dir).resolve()
    verify_snapshot(backup_dir)
    for path in sorted(backup_dir.rglob("*"), reverse=True):
        os.chmod(path, 0o500 if path.is_dir() else 0o400)
    os.chmod(backup_dir, 0o500)
