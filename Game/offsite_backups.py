"""Verified off-site replication for encrypted database recovery points."""

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from .backups import BackupError, BackupResult, verify_backup
from .observability import redact_text


RCLONE_REMOTE = "umaclubr2"
DEFAULT_FRESHNESS_HOURS = 26.0
DEFAULT_DAILY_RETENTION = 30
DEFAULT_MONTHLY_RETENTION = 12
DAILY_MANIFEST_PATTERN = re.compile(
    r"^(?P<backup_id>\d{8}T\d{6}\.\d{6}Z)\.json$"
)
MONTHLY_MANIFEST_PATTERN = re.compile(
    r"^(?P<group>\d{4}-\d{2})__(?P<backup_id>\d{8}T\d{6}\.\d{6}Z)\.json$"
)


class OffsiteBackupError(RuntimeError):
    """Raised when off-site storage is unsafe, unavailable, or stale."""


@dataclass(frozen=True)
class ReplicationResult:
    backup_id: str
    created_at: str
    daily_manifest_key: str
    monthly_manifest_key: str
    removed_daily: int
    removed_monthly: int


def utc_now():
    return datetime.now(timezone.utc)


def _positive_integer(value, name):
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise OffsiteBackupError(f"{name} must be a positive integer.") from exc
    if parsed < 1:
        raise OffsiteBackupError(f"{name} must be a positive integer.")
    return parsed


def _settings(environment=None):
    source = os.environ if environment is None else environment
    required = {
        "UMACLUB_R2_ACCESS_KEY_ID": source.get("UMACLUB_R2_ACCESS_KEY_ID"),
        "UMACLUB_R2_SECRET_ACCESS_KEY": source.get(
            "UMACLUB_R2_SECRET_ACCESS_KEY"
        ),
        "UMACLUB_R2_ENDPOINT": source.get("UMACLUB_R2_ENDPOINT"),
        "UMACLUB_R2_BUCKET": source.get("UMACLUB_R2_BUCKET"),
    }
    missing = [name for name, value in required.items() if not str(value or "").strip()]
    if missing:
        raise OffsiteBackupError(
            "Missing off-site backup setting(s): " + ", ".join(sorted(missing))
        )

    endpoint = str(required["UMACLUB_R2_ENDPOINT"]).strip().rstrip("/")
    parsed_endpoint = urlparse(endpoint)
    if (
        parsed_endpoint.scheme != "https"
        or not parsed_endpoint.hostname
        or parsed_endpoint.username
        or parsed_endpoint.password
        or parsed_endpoint.query
        or parsed_endpoint.fragment
    ):
        raise OffsiteBackupError(
            "UMACLUB_R2_ENDPOINT must be a credential-free HTTPS endpoint."
        )

    bucket = str(required["UMACLUB_R2_BUCKET"]).strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket):
        raise OffsiteBackupError("UMACLUB_R2_BUCKET is not a valid private bucket name.")

    prefix = str(source.get("UMACLUB_R2_PREFIX", "umaclubbot/production")).strip("/")
    if not prefix or any(
        part in {"", ".", ".."} for part in prefix.split("/")
    ):
        raise OffsiteBackupError("UMACLUB_R2_PREFIX must be a safe object prefix.")

    return {
        "access_key_id": str(required["UMACLUB_R2_ACCESS_KEY_ID"]).strip(),
        "secret_access_key": str(
            required["UMACLUB_R2_SECRET_ACCESS_KEY"]
        ).strip(),
        "endpoint": endpoint,
        "bucket": bucket,
        "prefix": prefix,
        "daily_retention": _positive_integer(
            source.get("UMACLUB_BACKUP_DAILY_RETENTION", DEFAULT_DAILY_RETENTION),
            "UMACLUB_BACKUP_DAILY_RETENTION",
        ),
        "monthly_retention": _positive_integer(
            source.get(
                "UMACLUB_BACKUP_MONTHLY_RETENTION",
                DEFAULT_MONTHLY_RETENTION,
            ),
            "UMACLUB_BACKUP_MONTHLY_RETENTION",
        ),
    }


def _rclone_environment(settings, environment=None):
    process_environment = dict(os.environ if environment is None else environment)
    process_environment.update(
        {
            "RCLONE_CONFIG_UMACLUBR2_TYPE": "s3",
            "RCLONE_CONFIG_UMACLUBR2_PROVIDER": "Cloudflare",
            "RCLONE_CONFIG_UMACLUBR2_ACCESS_KEY_ID": settings["access_key_id"],
            "RCLONE_CONFIG_UMACLUBR2_SECRET_ACCESS_KEY": settings[
                "secret_access_key"
            ],
            "RCLONE_CONFIG_UMACLUBR2_ENDPOINT": settings["endpoint"],
            "RCLONE_CONFIG_UMACLUBR2_ACL": "private",
            "RCLONE_CONFIG_UMACLUBR2_NO_CHECK_BUCKET": "true",
        }
    )
    return process_environment


def _run_rclone(arguments, *, settings, environment=None):
    command = ["rclone", "--config", os.devnull, *arguments]
    try:
        return subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            env=_rclone_environment(settings, environment),
        )
    except FileNotFoundError as exc:
        raise OffsiteBackupError(
            "rclone is required for off-site backup operations."
        ) from exc
    except subprocess.CalledProcessError as exc:
        detail = redact_text((exc.stderr or exc.stdout or "").strip())
        suffix = f": {detail}" if detail else "."
        raise OffsiteBackupError(f"Off-site storage operation failed{suffix}") from exc


def _object_key(relative_key, settings):
    relative = str(relative_key).strip("/")
    if not relative or any(part in {"", ".", ".."} for part in relative.split("/")):
        raise OffsiteBackupError("Unsafe off-site object key.")
    return f"{settings['prefix']}/{relative}"


def _remote(relative_key, settings):
    key = _object_key(relative_key, settings)
    return f"{RCLONE_REMOTE}:{settings['bucket']}/{key}"


def _load_manifest(path):
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        artifact_name = Path(payload["artifact_name"]).name
        if artifact_name != payload["artifact_name"]:
            raise ValueError("unsafe artifact name")
        retention_class = payload["retention_class"]
        if retention_class not in {"daily", "monthly"}:
            raise ValueError("invalid retention class")
        return payload
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise OffsiteBackupError("Backup manifest is malformed.") from exc


def _upload_pair(manifest_path, *, settings, environment=None):
    manifest_path = Path(manifest_path)
    manifest = _load_manifest(manifest_path)
    folder = manifest["retention_class"]
    artifact_path = manifest_path.parent / manifest["artifact_name"]
    if not artifact_path.is_file():
        raise OffsiteBackupError("Encrypted backup artifact is missing.")
    artifact_key = f"{folder}/{artifact_path.name}"
    manifest_key = f"{folder}/{manifest_path.name}"
    _run_rclone(
        ["copyto", str(artifact_path), _remote(artifact_key, settings)],
        settings=settings,
        environment=environment,
    )
    _run_rclone(
        ["copyto", str(manifest_path), _remote(manifest_key, settings)],
        settings=settings,
        environment=environment,
    )
    return manifest_key, artifact_key


def _download_and_verify(manifest_key, *, settings, master_key, environment=None):
    folder = Path(manifest_key).parent.as_posix()
    with tempfile.TemporaryDirectory(prefix="umaclub-offsite-verify-") as temp_name:
        destination = Path(temp_name)
        local_manifest = destination / Path(manifest_key).name
        _run_rclone(
            ["copyto", _remote(manifest_key, settings), str(local_manifest)],
            settings=settings,
            environment=environment,
        )
        manifest = _load_manifest(local_manifest)
        local_artifact = destination / manifest["artifact_name"]
        artifact_key = f"{folder}/{manifest['artifact_name']}"
        _run_rclone(
            ["copyto", _remote(artifact_key, settings), str(local_artifact)],
            settings=settings,
            environment=environment,
        )
        try:
            verify_backup(local_manifest, master_key=master_key)
        except (BackupError, OSError, ValueError) as exc:
            raise OffsiteBackupError(
                "The uploaded off-site recovery point failed verification."
            ) from exc


def _remote_names(folder, *, settings, environment=None):
    result = _run_rclone(
        ["lsjson", _remote(folder, settings), "--files-only", "--max-depth", "1"],
        settings=settings,
        environment=environment,
    )
    try:
        entries = json.loads(result.stdout)
        return {
            Path(entry["Name"]).name
            for entry in entries
            if not entry.get("IsDir", False) and entry.get("Name")
        }
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise OffsiteBackupError("Off-site object listing was malformed.") from exc


def _retention_removals(names, *, retention_class, keep):
    pattern = (
        DAILY_MANIFEST_PATTERN
        if retention_class == "daily"
        else MONTHLY_MANIFEST_PATTERN
    )
    parsed = []
    for name in names:
        match = pattern.fullmatch(name)
        if not match:
            continue
        backup_id = match.group("backup_id")
        group = backup_id[:8] if retention_class == "daily" else match.group("group")
        parsed.append((backup_id, group, name))

    newest_by_group = {}
    for backup_id, group, name in sorted(parsed, reverse=True):
        newest_by_group.setdefault(group, (backup_id, name))
    retained_groups = set(sorted(newest_by_group, reverse=True)[:keep])
    return [
        name
        for backup_id, group, name in parsed
        if group not in retained_groups
        or newest_by_group[group] != (backup_id, name)
    ]


def _prune_remote(retention_class, keep, *, settings, environment=None):
    names = _remote_names(
        retention_class,
        settings=settings,
        environment=environment,
    )
    manifests = _retention_removals(
        names,
        retention_class=retention_class,
        keep=keep,
    )
    for manifest_name in manifests:
        stem = Path(manifest_name).stem
        for name in (f"{stem}.enc", manifest_name):
            if name in names:
                _run_rclone(
                    [
                        "deletefile",
                        _remote(f"{retention_class}/{name}", settings),
                    ],
                    settings=settings,
                    environment=environment,
                )
    return len(manifests)


def _write_latest_marker(payload, *, settings, environment=None):
    with tempfile.TemporaryDirectory(prefix="umaclub-offsite-status-") as temp_name:
        marker = Path(temp_name) / "latest.json"
        marker.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.chmod(marker, 0o600)
        _run_rclone(
            ["copyto", str(marker), _remote("status/latest.json", settings)],
            settings=settings,
            environment=environment,
        )


def replicate_backup(result, *, master_key, environment=None):
    """Upload, download, authenticate, retain, and mark one recovery point."""
    if not isinstance(result, BackupResult):
        raise TypeError("result must be a BackupResult")
    settings = _settings(environment)
    daily_manifest = _load_manifest(result.daily_manifest)
    monthly_manifest = _load_manifest(result.monthly_manifest)
    if daily_manifest["backup_id"] != monthly_manifest["backup_id"]:
        raise OffsiteBackupError("Daily and monthly recovery points do not match.")

    daily_key, _ = _upload_pair(
        result.daily_manifest,
        settings=settings,
        environment=environment,
    )
    monthly_key, _ = _upload_pair(
        result.monthly_manifest,
        settings=settings,
        environment=environment,
    )
    _download_and_verify(
        daily_key,
        settings=settings,
        master_key=master_key,
        environment=environment,
    )
    _download_and_verify(
        monthly_key,
        settings=settings,
        master_key=master_key,
        environment=environment,
    )

    removed_daily = _prune_remote(
        "daily",
        settings["daily_retention"],
        settings=settings,
        environment=environment,
    )
    removed_monthly = _prune_remote(
        "monthly",
        settings["monthly_retention"],
        settings=settings,
        environment=environment,
    )
    source_environment = os.environ if environment is None else environment
    marker = {
        "format_version": 1,
        "backup_id": daily_manifest["backup_id"],
        "created_at": daily_manifest["created_at"],
        "engine": daily_manifest["engine"],
        "release": (
            source_environment.get("UMACLUB_RELEASE")
            or source_environment.get("RENDER_GIT_COMMIT")
            or "unversioned"
        ),
        "daily_manifest": daily_key,
        "monthly_manifest": monthly_key,
    }
    _write_latest_marker(marker, settings=settings, environment=environment)
    return ReplicationResult(
        backup_id=marker["backup_id"],
        created_at=marker["created_at"],
        daily_manifest_key=daily_key,
        monthly_manifest_key=monthly_key,
        removed_daily=removed_daily,
        removed_monthly=removed_monthly,
    )


def load_latest_marker(*, environment=None):
    settings = _settings(environment)
    result = _run_rclone(
        ["cat", _remote("status/latest.json", settings)],
        settings=settings,
        environment=environment,
    )
    try:
        marker = json.loads(result.stdout)
        created_at = datetime.fromisoformat(marker["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("timestamp is not timezone-aware")
        for key in ("backup_id", "engine", "daily_manifest", "monthly_manifest"):
            if not str(marker[key]).strip():
                raise ValueError(f"missing {key}")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise OffsiteBackupError("Latest off-site backup marker is malformed.") from exc
    return marker


def check_backup_freshness(
    *,
    max_age_hours=DEFAULT_FRESHNESS_HOURS,
    now=None,
    environment=None,
):
    """Fail when the last verified off-site recovery point is too old."""
    try:
        threshold = float(max_age_hours)
    except (TypeError, ValueError) as exc:
        raise OffsiteBackupError("Backup freshness threshold must be positive.") from exc
    if threshold <= 0:
        raise OffsiteBackupError("Backup freshness threshold must be positive.")
    marker = load_latest_marker(environment=environment)
    created_at = datetime.fromisoformat(marker["created_at"]).astimezone(timezone.utc)
    current = (now or utc_now()).astimezone(timezone.utc)
    age_hours = (current - created_at).total_seconds() / 3600.0
    if age_hours < -5 / 60:
        raise OffsiteBackupError("Latest backup timestamp is unexpectedly in the future.")
    if age_hours > threshold:
        raise OffsiteBackupError(
            f"Latest verified off-site backup is {age_hours:.1f} hours old; "
            f"maximum is {threshold:.1f}."
        )
    return {"marker": marker, "age_hours": max(0.0, age_hours)}


def fetch_latest_backup(destination, *, master_key, environment=None):
    """Download and verify the latest daily recovery point into a clean path."""
    destination = Path(destination).resolve()
    if destination.exists():
        raise OffsiteBackupError(
            "Off-site restore destination already exists; use a clean path."
        )
    marker = load_latest_marker(environment=environment)
    settings = _settings(environment)
    destination.mkdir(parents=True, mode=0o700)
    try:
        manifest_key = marker["daily_manifest"]
        manifest_path = destination / Path(manifest_key).name
        _run_rclone(
            ["copyto", _remote(manifest_key, settings), str(manifest_path)],
            settings=settings,
            environment=environment,
        )
        manifest = _load_manifest(manifest_path)
        artifact_path = destination / manifest["artifact_name"]
        artifact_key = f"{Path(manifest_key).parent.as_posix()}/{artifact_path.name}"
        _run_rclone(
            ["copyto", _remote(artifact_key, settings), str(artifact_path)],
            settings=settings,
            environment=environment,
        )
        verify_backup(manifest_path, master_key=master_key)
        return manifest_path
    except Exception:
        for child in destination.iterdir():
            child.unlink(missing_ok=True)
        destination.rmdir()
        raise
