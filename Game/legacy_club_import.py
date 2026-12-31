"""One-time, idempotent import of pre-Phase-4 mutable JSON state."""

import hashlib
import json
from pathlib import Path

from .club_state import (
    legacy_import_digest,
    mark_award_counters_applied,
    mark_existing_membership_events_delivered,
    mark_report_imported_posted,
    record_legacy_import,
    save_future_excuses,
    save_members,
    save_monthly_awards,
    save_monthly_discipline,
    save_rank_history,
    save_report,
    save_strikes,
    save_weekly_results,
    seed_legacy_membership_history,
    upsert_snapshot,
)
from app_core.time_utils import effective_data_date


JSON_STATE_FILES = (
    "members.json",
    "weekly_results.json",
    "strikes.json",
    "monthly_awards.json",
    "awards_history.json",
    "weekly_reports.json",
    "monthly_reports.json",
    "club_history.json",
    "future_excused.json",
    "posted_reports.json",
    "report_history.json",
    "monthly_strike_history.json",
    "member_status_state.json",
)


def _read_json(path, default):
    if not path.is_file():
        return default
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _already_imported(club_id, source_name, digest):
    previous = legacy_import_digest(club_id, source_name)
    if previous is None:
        return False
    if previous != digest:
        raise RuntimeError(
            f"{source_name} changed after it was imported. Use an audited "
            "manual repair instead of silently importing it again."
        )
    return True


def inspect_legacy_state(project_root):
    root = Path(project_root).resolve()
    sources = []
    for name in JSON_STATE_FILES:
        path = root / name
        if path.is_file():
            sources.append((name, path, _digest(path)))
    history_dir = root / "Historical Data"
    if history_dir.is_dir():
        for path in sorted(history_dir.glob("*.json")):
            sources.append((f"Historical Data/{path.name}", path, _digest(path)))
    return sources


def require_legacy_state_imported(project_root, club_id):
    """Refuse to start database-only sync while legacy state is unimported."""
    missing = []
    for name, _path, digest in inspect_legacy_state(project_root):
        previous = legacy_import_digest(club_id, name)
        if previous is None:
            missing.append(name)
        elif previous != digest:
            raise RuntimeError(
                f"Legacy state source {name} changed after import. Run an "
                "audited repair before synchronizing."
            )
    if missing:
        preview = ", ".join(missing[:4])
        if len(missing) > 4:
            preview += f", and {len(missing) - 4} more"
        raise RuntimeError(
            "Phase 4 club state has not been imported. Preview and apply "
            "scripts/import_legacy_club_state.py before starting sync. "
            f"Pending: {preview}."
        )


def import_legacy_state(project_root, club_id, *, dry_run=True):
    root = Path(project_root).resolve()
    club_id = int(club_id)
    sources = inspect_legacy_state(root)
    pending = [
        (name, path, digest)
        for name, path, digest in sources
        if not _already_imported(club_id, name, digest)
    ]
    summary = {
        "club_id": club_id,
        "found": len(sources),
        "pending": len(pending),
        "imported": [],
        "dry_run": bool(dry_run),
    }
    if dry_run or not pending:
        return summary

    pending_names = {name for name, _path, _digest_value in pending}
    members = _read_json(root / "members.json", {})
    weekly_results = _read_json(root / "weekly_results.json", {})
    strikes = _read_json(root / "strikes.json", {})
    awards = _read_json(root / "monthly_awards.json", {})
    awards_history = _read_json(root / "awards_history.json", {})
    rank_history = _read_json(root / "club_history.json", {})
    future_excuses = _read_json(root / "future_excused.json", {})
    weekly_reports = _read_json(root / "weekly_reports.json", {})
    monthly_reports = _read_json(root / "monthly_reports.json", {})
    monthly_discipline = _read_json(root / "monthly_strike_history.json", {})
    posted_reports = _read_json(root / "posted_reports.json", {})
    report_history = _read_json(root / "report_history.json", {})
    member_status = _read_json(root / "member_status_state.json", {})

    if "members.json" in pending_names:
        save_members(club_id, members)
    if "weekly_results.json" in pending_names:
        save_weekly_results(club_id, weekly_results)
    if "strikes.json" in pending_names:
        save_strikes(club_id, strikes)
    if "monthly_awards.json" in pending_names:
        save_monthly_awards(club_id, awards)
    if "awards_history.json" in pending_names:
        for period_key, applied in awards_history.items():
            if applied:
                mark_award_counters_applied(club_id, period_key)
    if "club_history.json" in pending_names:
        save_rank_history(club_id, rank_history)
    if "future_excused.json" in pending_names:
        save_future_excuses(club_id, future_excuses)
    if "monthly_strike_history.json" in pending_names:
        save_monthly_discipline(club_id, monthly_discipline)
    if "weekly_reports.json" in pending_names:
        for report_key, content in weekly_reports.items():
            period_key = str(report_key).rsplit("-week", 1)[0]
            save_report(club_id, report_key, "weekly", period_key, content)
    if "monthly_reports.json" in pending_names:
        for period_key, content in monthly_reports.items():
            save_report(
                club_id,
                f"monthly-{period_key}",
                "monthly",
                period_key,
                content,
            )
    if pending_names & {"posted_reports.json", "report_history.json"}:
        delivery_markers = {
            str(key)
            for source in (posted_reports, report_history)
            for key, delivered in dict(source).items()
            if delivered
        }
        for report_key in delivery_markers:
            mark_report_imported_posted(club_id, report_key)

    if pending_names & {"members.json", "member_status_state.json"}:
        seed_legacy_membership_history(club_id, members, member_status)

    history_sources = [
        (name, path)
        for name, path, _digest_value in pending
        if name.startswith("Historical Data/")
    ]
    current_key = effective_data_date().strftime("%Y-%m")
    for name, path in history_sources:
        period_key = path.stem
        payload = _read_json(path, {})
        snapshot_type = "current" if period_key == current_key else "historical_final"
        upsert_snapshot(
            club_id,
            period_key,
            payload,
            snapshot_type=snapshot_type,
            source_updated_at=_source_updated_at(payload),
            finalized=snapshot_type == "historical_final",
        )

    # Existing events predate database-backed delivery and must not be replayed.
    mark_existing_membership_events_delivered(club_id)
    for name, path, digest in pending:
        record_legacy_import(
            club_id,
            name,
            digest,
            {"bytes": path.stat().st_size},
        )
        summary["imported"].append(name)
    summary["dry_run"] = False
    return summary


def _source_updated_at(payload):
    timestamps = [
        str(member.get("last_updated"))
        for member in payload.get("members", [])
        if member.get("last_updated")
    ]
    circle = payload.get("circle") or {}
    for key in ("last_updated", "last_live_update", "yesterday_updated"):
        if circle.get(key):
            timestamps.append(str(circle[key]))
    return max(timestamps) if timestamps else None
