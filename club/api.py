"""Public accessors for the centralized uma.moe client and cache."""

import asyncio

from Game.uma_moe_cache import UmaMoeCircleCache, record_request_event
from Game.uma_moe_client import UmaMoeClient
from app_core.project_config import require_project_config
from app_core.time_utils import effective_data_date


_default_client = None
_default_cache = None


async def _record_request_event_async(**event):
    await asyncio.to_thread(record_request_event, **event)


def get_uma_moe_cache():
    global _default_cache, _default_client
    config = require_project_config("api_key")
    api_key = str(config["api_key"])
    if _default_client is None or _default_client.api_key != api_key:
        _default_client = UmaMoeClient(
            api_key,
            metric_recorder=_record_request_event_async,
        )
        _default_cache = UmaMoeCircleCache(_default_client)
    return _default_cache


def get_uma_moe_client():
    """Return the shared client for requests that must bypass circle caches."""
    get_uma_moe_cache()
    return _default_client


async def close_uma_moe_client():
    global _default_cache, _default_client
    if _default_client is not None:
        await _default_client.close()
    _default_client = None
    _default_cache = None


async def get_circle_snapshot(
    year=None,
    month=None,
    *,
    circle_id=None,
    club_id=None,
    force=False,
    bypass_backoff=False,
    allow_stale=True,
):
    config_fields = ["api_key"]
    if circle_id is None:
        config_fields.append("circle_id")
    config = require_project_config(*config_fields)
    data_date = effective_data_date()
    if year is None:
        year = data_date.year
    if month is None:
        month = data_date.month
    if circle_id is None:
        circle_id = config["circle_id"]
    cache = get_uma_moe_cache()
    return await cache.get_circle(
        circle_id,
        year,
        month,
        club_id=club_id,
        force=force,
        bypass_backoff=bypass_backoff,
        allow_stale=allow_stale,
    )


async def get_circle_data_async(year=None, month=None, **kwargs):
    snapshot = await get_circle_snapshot(year, month, **kwargs)
    return snapshot.payload


def get_circle_data(year=None, month=None, **kwargs):
    """Compatibility wrapper for scripts running outside an event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        async def run_once():
            try:
                return await get_circle_data_async(year, month, **kwargs)
            finally:
                await close_uma_moe_client()

        return asyncio.run(run_once())
    raise RuntimeError(
        "get_circle_data() cannot block an active event loop; "
        "await get_circle_data_async() instead."
    )


def reset_uma_moe_client_for_tests():
    global _default_cache, _default_client
    _default_client = None
    _default_cache = None
