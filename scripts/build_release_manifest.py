#!/usr/bin/env python3
"""Build non-secret provenance metadata for an immutable release."""

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(*arguments):
    return subprocess.run(
        ["git", *arguments],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def build_manifest(*, allow_dirty=False):
    dirty = bool(git("status", "--porcelain"))
    if dirty and not allow_dirty:
        raise RuntimeError("Release manifests require a clean Git worktree.")
    migrations = []
    migration_dir = ROOT / "migrations" / "postgresql"
    for path in sorted(migration_dir.glob("*.sql")):
        migrations.append(
            {"path": str(path.relative_to(ROOT)), "sha256": sha256_file(path)}
        )
    return {
        "format_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": git("rev-parse", "HEAD"),
        "git_describe": git("describe", "--always", "--dirty", "--tags"),
        "dirty": dirty,
        "requirements_lock_sha256": sha256_file(ROOT / "requirements.lock"),
        "dockerfile_sha256": sha256_file(ROOT / "Dockerfile"),
        "render_blueprint_sha256": sha256_file(ROOT / "render.yaml"),
        "postgresql_migrations": migrations,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = build_manifest(allow_dirty=args.allow_dirty)
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    serialized = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
