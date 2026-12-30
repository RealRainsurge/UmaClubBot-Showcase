"""Encrypted, authenticated database backups and clean restore drills."""

import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


BACKUP_MAGIC = b"UMACLBK1"
NONCE_SIZE = 12
TAG_SIZE = 16
CHUNK_SIZE = 1024 * 1024
DEFAULT_DAILY_RETENTION = 30
DEFAULT_MONTHLY_RETENTION = 12


class BackupError(RuntimeError):
    """Raised when a backup cannot be created, authenticated, or restored."""


@dataclass(frozen=True)
class BackupResult:
    daily_manifest: Path
    monthly_manifest: Path
    removed_daily: int
    removed_monthly: int


def utc_now():
    return datetime.now(timezone.utc)


def generate_backup_key():
    """Return a URL-safe representation of a new 256-bit backup key."""
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def load_backup_key(value=None):
    encoded = value or os.environ.get("UMACLUB_BACKUP_KEY")
    if not encoded:
        raise BackupError(
            "UMACLUB_BACKUP_KEY is required and must contain 32 random bytes "
            "encoded with URL-safe base64."
        )
    try:
        key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except (ValueError, TypeError) as exc:
        raise BackupError("UMACLUB_BACKUP_KEY is not valid base64.") from exc
    if len(key) != 32:
        raise BackupError("UMACLUB_BACKUP_KEY must decode to exactly 32 bytes.")
    return key


def _derive_key(master_key, purpose):
    return hmac.new(master_key, purpose, hashlib.sha256).digest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_manifest(manifest):
    authenticated = {
        key: value
        for key, value in manifest.items()
        if key != "manifest_hmac_sha256"
    }
    return json.dumps(
        authenticated,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sign_manifest(manifest, master_key):
    signed = dict(manifest)
    signed["manifest_hmac_sha256"] = hmac.new(
        _derive_key(master_key, b"manifest-v1"),
        _canonical_manifest(signed),
        hashlib.sha256,
    ).hexdigest()
    return signed


def _verify_manifest_signature(manifest, master_key):
    received = manifest.get("manifest_hmac_sha256", "")
    expected = _sign_manifest(manifest, master_key)["manifest_hmac_sha256"]
    if not hmac.compare_digest(received, expected):
        raise BackupError("Backup manifest authentication failed.")


def _write_json_atomic(path, payload):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def encrypt_file(source, destination, master_key):
    """Encrypt a file using streaming AES-256-GCM."""
    source = Path(source)
    destination = Path(destination)
    nonce = os.urandom(NONCE_SIZE)
    header = BACKUP_MAGIC + nonce
    encryptor = Cipher(
        algorithms.AES(_derive_key(master_key, b"payload-v1")),
        modes.GCM(nonce),
    ).encryptor()
    encryptor.authenticate_additional_data(header)

    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with source.open("rb") as source_handle, temporary.open("wb") as output:
            output.write(header)
            for chunk in iter(lambda: source_handle.read(CHUNK_SIZE), b""):
                output.write(encryptor.update(chunk))
            output.write(encryptor.finalize())
            output.write(encryptor.tag)
        os.chmod(temporary, 0o600)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def decrypt_file(source, destination, master_key):
    """Authenticate and decrypt a backup payload."""
    source = Path(source)
    destination = Path(destination)
    minimum_size = len(BACKUP_MAGIC) + NONCE_SIZE + TAG_SIZE
    if source.stat().st_size < minimum_size:
        raise BackupError("Encrypted backup is truncated.")

    with source.open("rb") as encrypted:
        header = encrypted.read(len(BACKUP_MAGIC) + NONCE_SIZE)
        if not header.startswith(BACKUP_MAGIC):
            raise BackupError("Encrypted backup has an unknown format.")
        nonce = header[len(BACKUP_MAGIC):]
        encrypted.seek(-TAG_SIZE, os.SEEK_END)
        tag = encrypted.read(TAG_SIZE)
        payload_end = encrypted.tell() - TAG_SIZE
        encrypted.seek(len(header))

        decryptor = Cipher(
            algorithms.AES(_derive_key(master_key, b"payload-v1")),
            modes.GCM(nonce, tag),
        ).decryptor()
        decryptor.authenticate_additional_data(header)

        temporary = destination.with_suffix(destination.suffix + ".tmp")
        try:
            with temporary.open("wb") as output:
                remaining = payload_end - len(header)
                while remaining:
                    chunk = encrypted.read(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        raise BackupError("Encrypted backup ended unexpectedly.")
                    output.write(decryptor.update(chunk))
                    remaining -= len(chunk)
                output.write(decryptor.finalize())
            os.chmod(temporary, 0o600)
            temporary.replace(destination)
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            if isinstance(exc, BackupError):
                raise
            raise BackupError("Encrypted backup authentication failed.") from exc


def _sqlite_snapshot(source, destination):
    source = Path(source).resolve()
    if not source.is_file():
        raise BackupError(f"SQLite database does not exist: {source}")
    with (
        closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)) as source_connection,
        closing(sqlite3.connect(destination, timeout=30)) as target_connection,
    ):
        source_connection.backup(target_connection)
    return _inspect_sqlite(destination)


def _inspect_sqlite(path):
    connection = sqlite3.connect(
        f"file:{Path(path).resolve()}?mode=ro",
        uri=True,
        timeout=30,
    )
    try:
        quick_check = connection.execute("PRAGMA quick_check").fetchone()[0]
        foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        table_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            """
        ).fetchone()[0]
        has_migrations = connection.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'schema_migrations'
            """
        ).fetchone()
        schema_version = None
        if has_migrations:
            row = connection.execute(
                "SELECT MAX(version) FROM schema_migrations"
            ).fetchone()
            schema_version = row[0]
    finally:
        connection.close()

    if quick_check != "ok":
        raise BackupError(f"SQLite integrity check failed: {quick_check}")
    if foreign_key_errors:
        raise BackupError(
            f"SQLite foreign-key check found {len(foreign_key_errors)} error(s)."
        )
    return {
        "quick_check": quick_check,
        "foreign_key_errors": 0,
        "table_count": int(table_count),
        "schema_version": schema_version,
    }


def _postgres_environment(database_url):
    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise BackupError("DATABASE_URL must use postgres:// or postgresql://.")
    if not parsed.hostname or not parsed.path.strip("/"):
        raise BackupError("DATABASE_URL must include a host and database name.")
    environment = os.environ.copy()
    environment.update(
        {
            "PGHOST": parsed.hostname,
            "PGPORT": str(parsed.port or 5432),
            "PGDATABASE": unquote(parsed.path.lstrip("/")),
        }
    )
    if parsed.username:
        environment["PGUSER"] = unquote(parsed.username)
    if parsed.password:
        environment["PGPASSWORD"] = unquote(parsed.password)
    query = parse_qs(parsed.query)
    if query.get("sslmode"):
        environment["PGSSLMODE"] = query["sslmode"][-1]
    return environment


def _run(command, *, environment=None):
    try:
        return subprocess.run(
            command,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise BackupError(f"Required command is unavailable: {command[0]}") from exc
    except subprocess.CalledProcessError as exc:
        message = (exc.stderr or exc.stdout or "command failed").strip()
        raise BackupError(f"{command[0]} failed: {message}") from exc


def _postgres_server_major(environment):
    result = _run(
        [
            "psql",
            "--no-psqlrc",
            "--tuples-only",
            "--command",
            "SHOW server_version_num;",
        ],
        environment=environment,
    )
    try:
        version_number = int(result.stdout.strip())
        return version_number // 10000 if version_number >= 100000 else version_number // 100
    except ValueError as exc:
        raise BackupError("Could not determine PostgreSQL server version.") from exc


def _postgres_tool_major(command):
    result = _run([command, "--version"])
    match = re.search(r"\b(\d+)(?:\.\d+)*\b", result.stdout)
    if match is None:
        raise BackupError(f"Could not determine {command} version.")
    return int(match.group(1))


def _require_matching_postgres_major(tool, environment, *, archive_major=None):
    client_major = _postgres_tool_major(tool)
    server_major = _postgres_server_major(environment)
    if client_major != server_major:
        raise BackupError(
            f"{tool} major version {client_major} does not match PostgreSQL "
            f"server major version {server_major}. Install and use matching "
            "PostgreSQL client tools before creating or restoring backups."
        )
    if archive_major is not None and client_major != int(archive_major):
        raise BackupError(
            f"{tool} major version {client_major} does not match backup archive "
            f"major version {archive_major}."
        )
    return client_major, server_major


def _postgres_snapshot(database_url, destination):
    environment = _postgres_environment(database_url)
    dump_major, server_major = _require_matching_postgres_major(
        "pg_dump",
        environment,
    )
    _run(
        [
            "pg_dump",
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file",
            str(destination),
        ],
        environment=environment,
    )
    inspection = _inspect_postgres_archive(destination)
    inspection.update(
        {
            "pg_dump_major": dump_major,
            "source_server_major": server_major,
        }
    )
    return inspection


def _inspect_postgres_archive(path):
    result = _run(["pg_restore", "--list", str(path)])
    entries = [
        line for line in result.stdout.splitlines()
        if line and not line.startswith(";")
    ]
    if not entries:
        raise BackupError("PostgreSQL archive contains no restorable entries.")
    return {"archive_entries": len(entries), "format": "pg_dump_custom"}


def _delete_backup_pair(manifest_path):
    manifest_path = Path(manifest_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        artifact_name = manifest.get("artifact_name")
        if artifact_name:
            (manifest_path.parent / artifact_name).unlink(missing_ok=True)
    finally:
        manifest_path.unlink(missing_ok=True)


def _prune_directory(directory, *, grouping, keep):
    manifests = []
    for path in Path(directory).glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            created = datetime.fromisoformat(payload["created_at"])
        except (KeyError, ValueError, json.JSONDecodeError):
            continue
        group = created.date().isoformat() if grouping == "daily" else created.strftime("%Y-%m")
        manifests.append((created, group, path))

    newest_by_group = {}
    for created, group, path in sorted(manifests, reverse=True):
        newest_by_group.setdefault(group, (created, path))

    ordered_groups = []
    for _, group, _ in sorted(manifests, reverse=True):
        if group not in ordered_groups:
            ordered_groups.append(group)
    retained_groups = set(ordered_groups[:keep])
    removed = 0
    for created, group, path in manifests:
        newest_path = newest_by_group[group][1]
        if group not in retained_groups or path != newest_path:
            _delete_backup_pair(path)
            removed += 1
    return removed


def apply_retention(
    backup_root,
    *,
    daily_retention=DEFAULT_DAILY_RETENTION,
    monthly_retention=DEFAULT_MONTHLY_RETENTION,
):
    if daily_retention < 1 or monthly_retention < 1:
        raise ValueError("Backup retention values must be positive.")
    root = Path(backup_root)
    return (
        _prune_directory(root / "daily", grouping="daily", keep=daily_retention),
        _prune_directory(root / "monthly", grouping="monthly", keep=monthly_retention),
    )


def _copy_monthly(daily_manifest_path, backup_root, master_key):
    daily_manifest_path = Path(daily_manifest_path)
    daily_manifest = json.loads(daily_manifest_path.read_text(encoding="utf-8"))
    monthly_dir = Path(backup_root) / "monthly"
    monthly_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(monthly_dir, 0o700)

    month_key = datetime.fromisoformat(daily_manifest["created_at"]).strftime("%Y-%m")
    stem = f"{month_key}__{daily_manifest['backup_id']}"
    artifact_path = monthly_dir / f"{stem}.enc"
    source_artifact = daily_manifest_path.parent / daily_manifest["artifact_name"]
    temporary_artifact = artifact_path.with_suffix(".enc.tmp")
    shutil.copyfile(source_artifact, temporary_artifact)
    os.chmod(temporary_artifact, 0o600)
    temporary_artifact.replace(artifact_path)

    monthly_manifest = dict(daily_manifest)
    monthly_manifest["retention_class"] = "monthly"
    monthly_manifest["artifact_name"] = artifact_path.name
    monthly_manifest = _sign_manifest(monthly_manifest, master_key)
    monthly_manifest_path = monthly_dir / f"{stem}.json"
    _write_json_atomic(monthly_manifest_path, monthly_manifest)
    return monthly_manifest_path


def create_backup(
    *,
    engine,
    source,
    backup_root,
    master_key,
    created_at=None,
    daily_retention=DEFAULT_DAILY_RETENTION,
    monthly_retention=DEFAULT_MONTHLY_RETENTION,
):
    """Create, verify, publish, and prune one encrypted recovery point."""
    if engine not in {"sqlite", "postgresql"}:
        raise ValueError("engine must be sqlite or postgresql")
    created_at = created_at or utc_now()
    if created_at.tzinfo is None:
        raise ValueError("created_at must be timezone-aware")
    created_at = created_at.astimezone(timezone.utc)
    backup_id = created_at.strftime("%Y%m%dT%H%M%S.%fZ")
    root = Path(backup_root).resolve()
    daily_dir = root / "daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    os.chmod(daily_dir, 0o700)

    with tempfile.TemporaryDirectory(prefix="umaclub-backup-", dir=root) as temp_name:
        temp_dir = Path(temp_name)
        plain_path = temp_dir / ("database.sqlite3" if engine == "sqlite" else "database.dump")
        if engine == "sqlite":
            inspection = _sqlite_snapshot(source, plain_path)
        else:
            inspection = _postgres_snapshot(source, plain_path)

        artifact_path = daily_dir / f"{backup_id}.enc"
        encrypt_file(plain_path, artifact_path, master_key)
        manifest = {
            "format_version": 1,
            "backup_id": backup_id,
            "created_at": created_at.isoformat(),
            "engine": engine,
            "retention_class": "daily",
            "artifact_name": artifact_path.name,
            "encryption": "AES-256-GCM",
            "plaintext_sha256": _sha256_file(plain_path),
            "encrypted_sha256": _sha256_file(artifact_path),
            "plaintext_bytes": plain_path.stat().st_size,
            "inspection": inspection,
        }
        manifest = _sign_manifest(manifest, master_key)
        daily_manifest_path = daily_dir / f"{backup_id}.json"
        _write_json_atomic(daily_manifest_path, manifest)

        verify_backup(daily_manifest_path, master_key=master_key)
        monthly_manifest_path = _copy_monthly(
            daily_manifest_path,
            root,
            master_key,
        )
        verify_backup(monthly_manifest_path, master_key=master_key)

    removed_daily, removed_monthly = apply_retention(
        root,
        daily_retention=daily_retention,
        monthly_retention=monthly_retention,
    )
    return BackupResult(
        daily_manifest=daily_manifest_path,
        monthly_manifest=monthly_manifest_path,
        removed_daily=removed_daily,
        removed_monthly=removed_monthly,
    )


def verify_backup(manifest_path, *, master_key):
    """Authenticate a backup, decrypt it privately, and inspect its contents."""
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    _verify_manifest_signature(manifest, master_key)
    artifact = manifest_path.parent / manifest["artifact_name"]
    if _sha256_file(artifact) != manifest["encrypted_sha256"]:
        raise BackupError("Encrypted backup checksum does not match its manifest.")

    with tempfile.TemporaryDirectory(prefix="umaclub-verify-") as temp_name:
        plain_path = Path(temp_name) / "restored.payload"
        decrypt_file(artifact, plain_path, master_key)
        if _sha256_file(plain_path) != manifest["plaintext_sha256"]:
            raise BackupError("Decrypted backup checksum does not match its manifest.")
        if manifest["engine"] == "sqlite":
            inspection = _inspect_sqlite(plain_path)
        elif manifest["engine"] == "postgresql":
            inspection = _inspect_postgres_archive(plain_path)
        else:
            raise BackupError("Backup manifest names an unsupported database engine.")
    return {"manifest": manifest, "inspection": inspection}


def restore_sqlite_to_clean_path(manifest_path, destination, *, master_key):
    """Restore only to a nonexistent path; live overwrite is intentionally refused."""
    manifest_path = Path(manifest_path).resolve()
    destination = Path(destination).resolve()
    if destination.exists():
        raise BackupError(
            "Restore destination already exists. Restore drills and recovery must "
            "target a clean path."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("engine") != "sqlite":
        raise BackupError("This backup is not a SQLite recovery point.")
    _verify_manifest_signature(manifest, master_key)
    artifact = manifest_path.parent / manifest["artifact_name"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    decrypt_file(artifact, destination, master_key)
    if _sha256_file(destination) != manifest["plaintext_sha256"]:
        destination.unlink(missing_ok=True)
        raise BackupError("Restored SQLite checksum does not match the manifest.")
    sidecars = (
        destination.with_name(destination.name + "-wal"),
        destination.with_name(destination.name + "-shm"),
    )
    try:
        inspection = _inspect_sqlite(destination)
    except Exception:
        destination.unlink(missing_ok=True)
        for sidecar in sidecars:
            sidecar.unlink(missing_ok=True)
        raise
    # SQLite may create transient WAL/shared-memory companions while opening a
    # database whose journal mode is WAL, even for our read-only inspection.
    # A clean restore must be self-contained so it is safe to hand to a
    # cutover importer, which deliberately rejects active SQLite sidecars.
    for sidecar in sidecars:
        sidecar.unlink(missing_ok=True)
    os.chmod(destination, 0o600)
    return inspection


def restore_postgres_to_clean_database(
    manifest_path,
    target_database_url,
    *,
    master_key,
):
    """Restore into an existing but empty PostgreSQL database and validate it."""
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("engine") != "postgresql":
        raise BackupError("This backup is not a PostgreSQL recovery point.")
    _verify_manifest_signature(manifest, master_key)
    environment = _postgres_environment(target_database_url)
    inspection = manifest.get("inspection") or {}
    archive_major = inspection.get("pg_dump_major")
    if archive_major is None:
        raise BackupError(
            "PostgreSQL backup does not record its pg_dump major version. "
            "Create a new backup with the current recovery tooling."
        )
    _require_matching_postgres_major(
        "pg_restore",
        environment,
        archive_major=archive_major,
    )
    database_name = environment["PGDATABASE"]
    existing = _run(
        [
            "psql",
            "--no-psqlrc",
            "--tuples-only",
            "--dbname",
            database_name,
            "--command",
            "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public';",
        ],
        environment=environment,
    )
    try:
        existing_count = int(existing.stdout.strip())
    except ValueError as exc:
        raise BackupError("Could not verify that the PostgreSQL target is empty.") from exc
    if existing_count:
        raise BackupError("PostgreSQL restore target is not empty; refusing restore.")

    with tempfile.TemporaryDirectory(prefix="umaclub-pg-restore-") as temp_name:
        archive = Path(temp_name) / "database.dump"
        artifact = manifest_path.parent / manifest["artifact_name"]
        decrypt_file(artifact, archive, master_key)
        if _sha256_file(archive) != manifest["plaintext_sha256"]:
            raise BackupError("Decrypted PostgreSQL checksum does not match.")
        _inspect_postgres_archive(archive)
        _run(
            [
                "pg_restore",
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                "--dbname",
                database_name,
                str(archive),
            ],
            environment=environment,
        )
    restored = _run(
        [
            "psql",
            "--no-psqlrc",
            "--tuples-only",
            "--dbname",
            database_name,
            "--command",
            "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public';",
        ],
        environment=environment,
    )
    restored_count = int(restored.stdout.strip())
    if restored_count < 1:
        raise BackupError("PostgreSQL restore completed without any public tables.")
    return {"table_count": restored_count}
