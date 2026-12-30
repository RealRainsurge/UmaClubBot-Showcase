"""Central asynchronous HTTP client for all uma.moe provider requests."""

import asyncio
import inspect
import json
import os
import random
import time
from collections import Counter, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import aiohttp


UMA_MOE_BASE_URL = "https://uma.moe"
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0
DEFAULT_READ_TIMEOUT_SECONDS = 20.0
DEFAULT_REQUEST_INTERVAL_SECONDS = 1.05
MAX_CONCURRENT_REQUESTS = 4
MAX_TRANSIENT_ATTEMPTS = 5
TRANSIENT_DELAYS_SECONDS = (1.0, 2.0, 4.0, 8.0)
CLOUDFLARE_RETRY_SECONDS = 60.0


@dataclass(frozen=True)
class TransportResponse:
    status: int
    headers: dict
    body: str


@dataclass(frozen=True)
class ProviderResponse:
    payload: dict
    status: int
    fetched_at: datetime
    attempts: int


class UmaMoeRequestError(RuntimeError):
    def __init__(
        self,
        message,
        *,
        kind,
        status=None,
        retry_after_seconds=None,
        attempts=1,
    ):
        self.kind = str(kind)
        self.status = status
        self.retry_after_seconds = retry_after_seconds
        self.attempts = int(attempts)
        super().__init__(str(message))


class UmaMoeClient:
    """Share rate limits, retries, metrics, and in-flight request coalescing."""

    def __init__(
        self,
        api_key,
        *,
        base_url=UMA_MOE_BASE_URL,
        max_concurrent=MAX_CONCURRENT_REQUESTS,
        request_interval_seconds=None,
        connect_timeout_seconds=DEFAULT_CONNECT_TIMEOUT_SECONDS,
        read_timeout_seconds=DEFAULT_READ_TIMEOUT_SECONDS,
        transport=None,
        metric_recorder=None,
        sleep=asyncio.sleep,
        monotonic=time.monotonic,
        utcnow=None,
        jitter=None,
    ):
        if not str(api_key or "").strip():
            raise ValueError("An uma.moe API key is required.")
        self.api_key = str(api_key).strip()
        self.base_url = str(base_url).rstrip("/")
        self.max_concurrent = max(1, min(int(max_concurrent), 4))
        if request_interval_seconds is None:
            request_interval_seconds = os.environ.get(
                "UMA_MOE_REQUEST_INTERVAL_SECONDS",
                DEFAULT_REQUEST_INTERVAL_SECONDS,
            )
        self.request_interval_seconds = max(0.0, float(request_interval_seconds))
        self.connect_timeout_seconds = float(connect_timeout_seconds)
        self.read_timeout_seconds = float(read_timeout_seconds)
        self.transport = transport
        self.metric_recorder = metric_recorder
        self.sleep = sleep
        self.monotonic = monotonic
        self.utcnow = utcnow or (lambda: datetime.now(timezone.utc))
        self.jitter = jitter or (lambda: random.uniform(0.05, 0.35))
        self._semaphore = asyncio.Semaphore(self.max_concurrent)
        self._spacing_lock = asyncio.Lock()
        self._inflight_lock = asyncio.Lock()
        self._inflight = {}
        self._closed = False
        self._last_request_started = None
        self._session = None
        self._request_times = deque()
        self._daily_request_times = deque()
        self._outcomes = Counter()

    async def close(self):
        self._closed = True
        tasks = tuple(self._inflight.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    def _forget_request(self, key, task):
        # This callback runs on the same event loop as _coalesced_request.
        if self._inflight.get(key) is task:
            self._inflight.pop(key, None)
        if not task.cancelled():
            # Observe an error even when every caller has disconnected.
            task.exception()

    async def _coalesced_request(self, key, fetch, *args):
        async with self._inflight_lock:
            if self._closed:
                raise RuntimeError("The uma.moe client is closed.")
            task = self._inflight.get(key)
            if task is None or task.done():
                task = asyncio.create_task(fetch(*args))
                self._inflight[key] = task
                task.add_done_callback(
                    lambda done: self._forget_request(key, done)
                )
        # Cancelling one waiter must not cancel the shared provider request.
        return await asyncio.shield(task)

    async def fetch_circle(self, circle_id, year, month):
        key = ("circle", str(circle_id), int(year), int(month))
        return await self._coalesced_request(
            key, self._fetch_circle_uncached, *key[1:]
        )

    async def fetch_profile(self, viewer_id):
        """Fetch a Trainer profile directly, without using a stale cache."""
        viewer_id = str(viewer_id)
        return await self._coalesced_request(
            ("profile", viewer_id), self._fetch_profile_uncached, viewer_id
        )

    async def _fetch_circle_uncached(self, circle_id, year, month):
        return await self._fetch_json_resource(
            path="/api/v4/circles",
            params={
                "circle_id": str(circle_id),
                "year": int(year),
                "month": int(month),
            },
            metric_circle_id=str(circle_id),
            metric_period_key=f"{int(year):04d}-{int(month):02d}",
            not_found_message="uma.moe did not find that club/month yet.",
        )

    async def _fetch_profile_uncached(self, viewer_id):
        return await self._fetch_json_resource(
            path=f"/api/v4/user/profile/{viewer_id}",
            params={},
            metric_circle_id=f"profile:{viewer_id}",
            metric_period_key="profile",
            not_found_message="uma.moe did not find that Trainer profile.",
        )

    async def _fetch_json_resource(
        self,
        *,
        path,
        params,
        metric_circle_id,
        metric_period_key,
        not_found_message,
    ):
        last_error = None
        for attempt in range(1, MAX_TRANSIENT_ATTEMPTS + 1):
            requested_at = self.utcnow()
            started = self.monotonic()
            status = None
            outcome = "success"
            try:
                response = await self._request_once(
                    path,
                    params=params,
                )
                status = int(response.status)
                if 200 <= status < 300:
                    try:
                        payload = json.loads(response.body)
                    except (TypeError, json.JSONDecodeError) as error:
                        outcome = "invalid_json"
                        raise UmaMoeRequestError(
                            "uma.moe returned invalid JSON.",
                            kind="invalid_json",
                            status=status,
                            attempts=attempt,
                        ) from error
                    if not isinstance(payload, dict):
                        outcome = "invalid_payload"
                        raise UmaMoeRequestError(
                            "uma.moe returned an unexpected payload.",
                            kind="invalid_payload",
                            status=status,
                            attempts=attempt,
                        )
                    return ProviderResponse(
                        payload=payload,
                        status=status,
                        fetched_at=self.utcnow(),
                        attempts=attempt,
                    )

                retry_after = self._retry_after_seconds(response.headers)
                if status in {400, 401, 403}:
                    outcome = f"http_{status}"
                    raise UmaMoeRequestError(
                        f"uma.moe rejected the request with HTTP {status}.",
                        kind="permanent_http",
                        status=status,
                        attempts=attempt,
                    )
                if status == 404:
                    outcome = "http_404"
                    raise UmaMoeRequestError(
                        not_found_message,
                        kind="not_found",
                        status=status,
                        attempts=attempt,
                    )
                if status == 429:
                    outcome = "rate_limited"
                    delay = (
                        retry_after
                        if retry_after is not None
                        else CLOUDFLARE_RETRY_SECONDS
                    )
                    last_error = UmaMoeRequestError(
                        "uma.moe rate limited the request.",
                        kind="rate_limited",
                        status=status,
                        retry_after_seconds=delay,
                        attempts=attempt,
                    )
                    if attempt >= MAX_TRANSIENT_ATTEMPTS:
                        raise last_error
                    await self.sleep(delay + float(self.jitter()))
                    continue
                if status >= 500:
                    outcome = "server_error"
                    last_error = UmaMoeRequestError(
                        f"uma.moe returned HTTP {status}.",
                        kind="server_error",
                        status=status,
                        attempts=attempt,
                    )
                    if attempt >= MAX_TRANSIENT_ATTEMPTS:
                        raise last_error
                    await self._sleep_for_transient_retry(attempt)
                    continue

                outcome = f"http_{status}"
                raise UmaMoeRequestError(
                    f"uma.moe returned unexpected HTTP {status}.",
                    kind="unexpected_http",
                    status=status,
                    attempts=attempt,
                )
            except asyncio.CancelledError:
                outcome = "cancelled"
                raise
            except UmaMoeRequestError:
                raise
            except (asyncio.TimeoutError, aiohttp.ServerTimeoutError) as error:
                outcome = "timeout"
                last_error = UmaMoeRequestError(
                    "uma.moe timed out.",
                    kind="timeout",
                    attempts=attempt,
                )
                if attempt >= MAX_TRANSIENT_ATTEMPTS:
                    raise last_error from error
                await self._sleep_for_transient_retry(attempt)
            except aiohttp.ClientError as error:
                outcome = "connection_error"
                last_error = UmaMoeRequestError(
                    f"uma.moe connection failed: {error}",
                    kind="connection_error",
                    attempts=attempt,
                )
                if attempt >= MAX_TRANSIENT_ATTEMPTS:
                    raise last_error from error
                await self._sleep_for_transient_retry(attempt)
            finally:
                completed_at = self.utcnow()
                latency_ms = max(0.0, (self.monotonic() - started) * 1000.0)
                await self._record_attempt(
                    circle_id=metric_circle_id,
                    period_key=metric_period_key,
                    requested_at=requested_at,
                    completed_at=completed_at,
                    status_code=status,
                    outcome=outcome,
                    attempt_number=attempt,
                    latency_ms=latency_ms,
                )
        raise last_error or UmaMoeRequestError(
            "uma.moe request failed.", kind="unknown"
        )

    async def _request_once(self, path, *, params):
        await self._reserve_request_start()
        async with self._semaphore:
            url = f"{self.base_url}{path}"
            headers = {"X-API-Key": self.api_key}
            timeout = aiohttp.ClientTimeout(
                total=self.connect_timeout_seconds + self.read_timeout_seconds,
                connect=self.connect_timeout_seconds,
                sock_read=self.read_timeout_seconds,
            )
            if self.transport is not None:
                result = self.transport(
                    url=url,
                    params=params,
                    headers=headers,
                    timeout=timeout,
                )
                if inspect.isawaitable(result):
                    result = await result
                return result
            if self._session is None or self._session.closed:
                self._session = aiohttp.ClientSession()
            async with self._session.get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            ) as response:
                return TransportResponse(
                    status=response.status,
                    headers=dict(response.headers),
                    body=await response.text(),
                )

    async def _reserve_request_start(self):
        async with self._spacing_lock:
            now = self.monotonic()
            if self._last_request_started is not None:
                wait_seconds = (
                    self._last_request_started
                    + self.request_interval_seconds
                    - now
                )
                if wait_seconds > 0:
                    await self.sleep(wait_seconds)
                    now = max(
                        self.monotonic(),
                        self._last_request_started + self.request_interval_seconds,
                    )
            self._last_request_started = now

    async def _sleep_for_transient_retry(self, attempt):
        delay_index = min(attempt - 1, len(TRANSIENT_DELAYS_SECONDS) - 1)
        await self.sleep(
            TRANSIENT_DELAYS_SECONDS[delay_index] + float(self.jitter())
        )

    def _retry_after_seconds(self, headers):
        raw_value = None
        for name, value in dict(headers or {}).items():
            if str(name).lower() == "retry-after":
                raw_value = str(value).strip()
                break
        if not raw_value:
            return None
        try:
            return max(0.0, float(raw_value))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(raw_value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return max(0.0, (retry_at - self.utcnow()).total_seconds())
            except (TypeError, ValueError, OverflowError):
                return None

    async def _record_attempt(self, **event):
        requested_at = event["requested_at"]
        self._request_times.append(requested_at)
        self._daily_request_times.append(requested_at)
        self._outcomes[event["outcome"]] += 1
        self._trim_metrics(self.utcnow())
        if self.metric_recorder is not None:
            try:
                result = self.metric_recorder(**event)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                # Telemetry must never turn a successful provider response into
                # an application failure. The in-memory counter still records it.
                self._outcomes["metric_recorder_error"] += 1

    def _trim_metrics(self, now):
        minute_cutoff = now.timestamp() - 60
        day_cutoff = now.timestamp() - 86400
        while (
            self._request_times
            and self._request_times[0].timestamp() < minute_cutoff
        ):
            self._request_times.popleft()
        while (
            self._daily_request_times
            and self._daily_request_times[0].timestamp() < day_cutoff
        ):
            self._daily_request_times.popleft()

    def metrics_snapshot(self):
        self._trim_metrics(self.utcnow())
        requests_last_minute = len(self._request_times)
        requests_last_day = len(self._daily_request_times)
        alerts = []
        if requests_last_minute >= 60:
            alerts.append("circle request rate reached the 60/minute contact threshold")
        if requests_last_day >= 100000:
            alerts.append("daily requests reached the 100,000 contact threshold")
        return {
            "requests_last_minute": requests_last_minute,
            "requests_last_day": requests_last_day,
            "outcomes": dict(self._outcomes),
            "alerts": alerts,
        }
