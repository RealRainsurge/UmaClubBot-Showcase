import argparse
import asyncio
from datetime import date

from club.api import close_uma_moe_client, get_circle_snapshot, get_uma_moe_cache
from Game.club_state import (
    load_finalized_month_keys,
    upsert_snapshot,
)
from app_core.project_config import require_project_config
from app_core.time_utils import effective_data_date


START_YEAR = 2025
START_MONTH = 11


def get_history_months(end_date=None):
    current_date = end_date or effective_data_date()
    months = []
    year = START_YEAR
    month = START_MONTH

    while (
        year < current_date.year
        or (year == current_date.year and month <= current_date.month)
    ):
        months.append((year, month))
        month += 1

        if month > 12:
            month = 1
            year += 1

    return months


def month_key(year, month):
    return f"{int(year):04d}-{int(month):02d}"


def parse_month_key(value):
    value = str(value).strip()
    try:
        year_text, month_text = value.split("-", 1)
        year = int(year_text)
        month = int(month_text)
        parsed = date(year, month, 1)
    except (TypeError, ValueError) as error:
        raise ValueError("A historical month must use YYYY-MM format.") from error
    if value != month_key(parsed.year, parsed.month):
        raise ValueError("A historical month must use YYYY-MM format.")
    return parsed.year, parsed.month


def previous_month(year, month):
    if int(month) == 1:
        return int(year) - 1, 12
    return int(year), int(month) - 1


async def download_month(
    config,
    year,
    month,
    label="Downloading",
    *,
    force=False,
    bypass_backoff=False,
    club_id=1,
):
    key = month_key(year, month)
    print(f"{label} {key}...")
    snapshot = await get_circle_snapshot(
        year,
        month,
        circle_id=config["circle_id"],
        club_id=int(club_id),
        force=force,
        bypass_backoff=bypass_backoff,
    )
    if force and not bypass_backoff and getattr(snapshot, "from_cache", False):
        print(
            f"Deferred Historical Data/{key}.json: the final provider "
            "refresh is still in its safe refresh/backoff window."
        )
        return None
    payload = snapshot.payload
    if not isinstance(payload, dict) or not payload.get("members"):
        print(
            f"Deferred Historical Data/{key}.json: "
            "uma.moe has not published member data for this month yet."
        )
        return None
    return payload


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


async def force_refresh_month(config, force_month, completed_months, *, club_id=1):
    year, month = parse_month_key(force_month)
    payload = await download_month(
        config,
        year,
        month,
        label="Force-refreshing",
        force=True,
        bypass_backoff=True,
        club_id=club_id,
    )
    if payload is None:
        return False
    key = month_key(year, month)
    current_date = effective_data_date()
    is_historical = (year, month) < (current_date.year, current_date.month)
    await asyncio.to_thread(
        upsert_snapshot,
        club_id,
        key,
        payload,
        snapshot_type="manual_repair",
        source_updated_at=_source_updated_at(payload),
        finalized=is_historical,
    )
    if is_historical:
        completed_months.add(key)
        await asyncio.to_thread(
            get_uma_moe_cache().mark_finalized,
            config["circle_id"],
            year,
            month,
        )
    return True


async def update_history_async(force_month=None, *, circle_id=None, club_id=1):
    config = require_project_config(
        "api_key",
        *(("circle_id",) if circle_id is None else ()),
    )
    if circle_id is not None:
        config = dict(config)
        config["circle_id"] = str(circle_id)
    club_id = int(club_id)
    completed_months = await asyncio.to_thread(load_finalized_month_keys, club_id)

    if force_month is not None:
        await force_refresh_month(
            config,
            force_month,
            completed_months,
            club_id=club_id,
        )
        print("\nFinished.")
        return

    current_date = effective_data_date()
    current_year = current_date.year
    current_month = current_date.month
    current_key = month_key(current_year, current_month)
    previous_year, previous_month_number = previous_month(
        current_year,
        current_month,
    )
    previous_key = month_key(previous_year, previous_month_number)

    cached_count = len(completed_months)
    if cached_count:
        print(
            f"[HISTORY] Using {cached_count} completed cached month(s) "
            "without downloading them again."
        )

    current_payload = await download_month(
        config,
        current_year,
        current_month,
        label="Downloading active month",
        club_id=club_id,
    )

    if current_payload is not None:
        history_start = (START_YEAR, START_MONTH)
        if (
            (previous_year, previous_month_number) >= history_start
            and previous_key not in completed_months
        ):
            previous_payload = await download_month(
                config,
                previous_year,
                previous_month_number,
                label="Finalizing previous month",
                force=True,
                club_id=club_id,
            )
            if previous_payload is not None:
                await asyncio.to_thread(
                    upsert_snapshot,
                    club_id,
                    previous_key,
                    previous_payload,
                    snapshot_type="historical_final",
                    source_updated_at=_source_updated_at(previous_payload),
                    finalized=True,
                )
                completed_months.add(previous_key)
                await asyncio.to_thread(
                    get_uma_moe_cache().mark_finalized,
                    config["circle_id"],
                    previous_year,
                    previous_month_number,
                )
        await asyncio.to_thread(
            upsert_snapshot,
            club_id,
            current_key,
            current_payload,
            snapshot_type="current",
            source_updated_at=_source_updated_at(current_payload),
        )

    expected_months = get_history_months(current_date)
    for year, month in expected_months:
        key = month_key(year, month)
        if key in {current_key, previous_key}:
            continue
        if key in completed_months:
            continue
        payload = await download_month(
            config,
            year,
            month,
            label="Backfilling missing month",
            club_id=club_id,
        )
        if payload is None:
            continue
        await asyncio.to_thread(
            upsert_snapshot,
            club_id,
            key,
            payload,
            snapshot_type="historical_final",
            source_updated_at=_source_updated_at(payload),
            finalized=True,
        )
        completed_months.add(key)

    print("\nFinished.")


def update_history(force_month=None, *, circle_id=None, club_id=1):
    """Compatibility wrapper for the standalone historical import script."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        async def run_once():
            try:
                return await update_history_async(
                    force_month=force_month,
                    circle_id=circle_id,
                    club_id=club_id,
                )
            finally:
                await close_uma_moe_client()

        return asyncio.run(run_once())
    raise RuntimeError(
        "update_history() cannot block an active event loop; "
        "await update_history_async() instead."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Refresh active Uma Club history or repair one cached month."
    )
    parser.add_argument(
        "--force",
        metavar="YYYY-MM",
        help="force-refresh one historical month even when it is cached",
    )
    arguments = parser.parse_args()
    update_history(force_month=arguments.force)
