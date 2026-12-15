"""Shared HTTP transport: one pooled client, per-host throttling, retries.

A single :class:`httpx.AsyncClient` is created by the application (for the MCP
servers: their lifespan) and published with :func:`set_http_state`, so
connections and TLS sessions are reused across calls instead of re-handshaking
on every request.

Throttling and host cooldown used to be module globals keyed on a single
timestamp shared by every host. They are now per host and owned by an
:class:`HttpState` instance, which keeps the state testable and stops a slow
EastMoney call from delaying a Tencent fallback.

Source adapters use :func:`get_json` / :func:`get_text` rather than the
low-level :func:`send_json_request` / :func:`send_text_request`: the wrappers merge the
shared browser headers, accept source-specific overrides and honour
:func:`fail_fast`.
"""

import asyncio
import json
import logging
import random
import time
import weakref
from collections.abc import AsyncGenerator, Callable, Generator, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from golden_duckie.core.errors import (
    HostCoolingDownError,
    SourcePayloadError,
    SourceUnavailableError,
    UpstreamError,
)

log = logging.getLogger(__name__)

_REQUEST_TIMEOUT_SECONDS: float = 15.0
_CONNECT_TIMEOUT_SECONDS: float = 5.0
_REQUEST_DEADLINE_SECONDS: float = 60.0
_MIN_REQUEST_INTERVAL_SECONDS: float = 1.5
_HOST_COOLDOWN_SECONDS: float = 15.0

DEFAULT_HEADERS: Mapping[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
}


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """How many times to retry, and with which backoff."""

    max_num_attempts: int = 3
    delays: tuple[float, ...] = (2.0, 6.0)
    jitter_seconds: float = 0.5
    retry_status: frozenset[int] = frozenset([408, 429])
    retry_server_errors: bool = True
    retry_payload_errors: bool = False
    retry_after_cap_seconds: float = 10.0

    def delay(self, attempt: int) -> float:
        if not self.delays:
            return 0.0
        base = self.delays[min(attempt - 1, len(self.delays) - 1)]
        if base <= 0 or self.jitter_seconds <= 0:
            return base
        return base + random.uniform(0.0, self.jitter_seconds)

    @classmethod
    def once(cls) -> RetryPolicy:
        """One attempt and no backoff: for a source that has a fallback."""
        return cls(max_num_attempts=1, delays=())


_retry_override: ContextVar[RetryPolicy | None] = ContextVar("astock_retry_override", default=None)


@contextmanager
def fail_fast() -> Generator[None]:
    """Give the source called inside this block a single attempt.

    The quote / K-line / snapshot / oil tools all have a fallback source, so
    spending the 2s + 6s backoff on a dead primary delays the whole call by
    ~9 seconds before the fallback is even tried.
    """
    token = _retry_override.set(RetryPolicy.once())
    try:
        yield
    finally:
        _retry_override.reset(token)


@dataclass(frozen=True, slots=True)
class HostHealthSnapshot:
    """Point-in-time transport health for one upstream host."""

    host: str
    num_failures: int
    cooling_down: bool
    retry_in_seconds: float | None


@dataclass(frozen=True, slots=True)
class FallbackEventRecord:
    """One failover warning recorded on an active HTTP state."""

    at: float
    context: str
    source: str
    error: str
    error_type: str = ""


class HostThrottle:
    """Keep a minimum gap between requests to the same host, per host.

    Hosts that fail repeatedly are put on cooldown so callers fail over to a
    fallback source immediately instead of retrying a dead endpoint.
    """

    def __init__(
        self,
        min_interval_seconds: float,
        cooldown_seconds: float,
        max_num_failures: int = 3,
    ) -> None:
        self._min_interval = min_interval_seconds
        self._cooldown = cooldown_seconds
        self._threshold = max_num_failures
        self._last_request: dict[str, float] = {}
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        self._cooling_until: dict[str, float] = {}
        self._failures: dict[str, int] = {}

    def _lock(self, host: str) -> asyncio.Lock:
        lock = self._locks.get(host)
        if lock is None:
            lock = self._locks[host] = asyncio.Lock()
        return lock

    def check(self, host: str) -> None:
        """Raise when the host is cooling down after recent failures."""
        remaining = self._cooling_until.get(host, 0.0) - time.monotonic()
        if remaining > 0:
            raise HostCoolingDownError(
                f"{host} is cooling down after recent failures; retry in {remaining:.0f}s.",
                source=host,
                retry_after=remaining,
            )

    async def wait_for_slot(self, host: str) -> None:
        """Reserve the next request start for ``host`` and wait for it.

        The lock only protects the reservation, not the network call: same-host
        requests may overlap while their *start times* remain paced by
        ``min_interval_seconds``.
        """
        async with self._lock(host):
            now = time.monotonic()
            scheduled = max(now, self._last_request.get(host, 0.0) + self._min_interval)
            self._last_request[host] = scheduled
        delay = scheduled - now
        if delay > 0:
            await asyncio.sleep(delay)

    def mark_ok(self, host: str) -> None:
        self._cooling_until.pop(host, None)
        self._failures.pop(host, None)

    def mark_down(self, host: str) -> None:
        failures = self._failures.get(host, 0) + 1
        self._failures[host] = failures
        if failures >= self._threshold:
            self._cooling_until[host] = time.monotonic() + self._cooldown

    def snapshot(self) -> list[HostHealthSnapshot]:
        """Expose per-host failure counts and cooldown state for diagnostics."""
        now = time.monotonic()
        hosts = sorted(set(self._failures) | set(self._cooling_until))
        return [
            HostHealthSnapshot(
                host=host,
                num_failures=self._failures.get(host, 0),
                cooling_down=(self._cooling_until.get(host, 0.0) - now) > 0,
                retry_in_seconds=(
                    round(self._cooling_until.get(host, 0.0) - now, 1)
                    if self._cooling_until.get(host, 0.0) - now > 0
                    else None
                ),
            )
            for host in hosts
        ]


@dataclass(slots=True)
class HttpState:
    """Connection-scoped HTTP resources shared by every tool of one server."""

    client: httpx.AsyncClient
    throttle: HostThrottle
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    deadline_seconds: float = 60.0
    fallback_events: list[FallbackEventRecord] = field(default_factory=list)

    def record_fallback(
        self,
        context: str,
        source: str,
        error: str,
        *,
        error_type: str | None = None,
    ) -> None:
        """Keep a bounded log of source failures and failover alerts."""
        self.fallback_events.append(
            FallbackEventRecord(
                at=time.monotonic(),
                context=context,
                source=source,
                error=error[:300],
                error_type=error_type or "",
            )
        )
        del self.fallback_events[:-50]


_current: ContextVar[HttpState | None] = ContextVar("golden_duckie_http_state", default=None)

# Process-level fallback for servers whose request tasks do not inherit the
# lifespan ContextVar (notably MCP stdio request readers created before the
# lifespan enters). Context-local test/user state still takes precedence.
_active_state: HttpState | None = None


def set_http_state(state: HttpState) -> None:
    _current.set(state)


def clear_http_state() -> None:
    _current.set(None)


def http_state() -> HttpState:
    """The state published by :func:`open_http_state`."""
    state = _current.get()
    if state is None:
        state = _active_state
    if state is None:
        raise UpstreamError(
            "HTTP transport is not initialised; enter "
            "golden_duckie.core.http.open_http_state() first"
        )
    return state


@asynccontextmanager
async def open_http_state() -> AsyncGenerator[HttpState]:
    """Create the shared client for one server process and publish it."""
    timeout = httpx.Timeout(
        _REQUEST_TIMEOUT_SECONDS,
        connect=_CONNECT_TIMEOUT_SECONDS,
    )
    state = HttpState(
        client=httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
        ),
        throttle=HostThrottle(
            min_interval_seconds=_MIN_REQUEST_INTERVAL_SECONDS,
            cooldown_seconds=_HOST_COOLDOWN_SECONDS,
        ),
        deadline_seconds=_REQUEST_DEADLINE_SECONDS,
    )
    global _active_state
    previous_active = _active_state
    token = _current.set(state)
    _active_state = state
    try:
        yield state
    finally:
        _current.reset(token)
        if _active_state is state:
            _active_state = previous_active
        await state.client.aclose()


def _host_of(url: str) -> str:
    """Host:port of a URL, used as the throttle key."""
    return urlparse(url).netloc or url


def _is_retryable(status: int, policy: RetryPolicy) -> bool:
    return status in policy.retry_status or (policy.retry_server_errors and 500 <= status < 600)


def _is_transient_http_error(exc: httpx.HTTPError) -> bool:
    """Network/timeout/protocol failures worth retrying; decoding bugs are payload errors."""
    return isinstance(
        exc,
        (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, httpx.ProxyError),
    )


def _parse_retry_after(value: str | None) -> float | None:
    """Parse ``Retry-After`` as seconds or an HTTP date."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(text)
        except TypeError, ValueError:
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        seconds = (retry_at - datetime.now(UTC)).total_seconds()
    return max(0.0, seconds)


@dataclass(frozen=True, slots=True)
class _AttemptFailure:
    message: str
    retry_after: str | None = None


async def _attempt_request[T](
    state: HttpState,
    host: str,
    url: str,
    decode: Callable[[httpx.Response], T | None],
    policy: RetryPolicy,
    *,
    params: Mapping[str, Any] | None,
    headers: Mapping[str, str] | None,
    timeout: float | None,
    json_body: dict[str, Any] | None,
    form_body: dict[str, str] | None = None,
) -> tuple[T | None, _AttemptFailure | None]:
    """Run one network attempt and normalize failures into a retry decision."""
    try:
        await state.throttle.wait_for_slot(host)
        if json_body is not None:
            response = await state.client.post(
                url,
                json=json_body,
                headers=headers,
                timeout=timeout,
            )
        elif form_body is not None:
            response = await state.client.post(
                url,
                data=form_body,
                headers=headers,
                timeout=timeout,
            )
        else:
            response = await state.client.get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
    except httpx.TimeoutException:
        return None, _AttemptFailure("timed out")
    except httpx.HTTPError as exc:
        if _is_transient_http_error(exc):
            return None, _AttemptFailure(f"{type(exc).__name__}: {exc}")
        raise SourcePayloadError(
            f"{host} request failed: {type(exc).__name__}: {exc}",
            source=host,
        ) from exc

    if response.status_code == 200:
        payload = decode(response)
        if payload is not None:
            state.throttle.mark_ok(host)
            return payload, None
        if not policy.retry_payload_errors:
            raise SourcePayloadError(
                f"{host} returned an unusable response body for {url}.",
                source=host,
            )
        return None, _AttemptFailure("unusable response body")
    if _is_retryable(response.status_code, policy):
        return None, _AttemptFailure(
            f"HTTP {response.status_code}",
            response.headers.get("Retry-After"),
        )
    raise UpstreamError(
        f"{host} rejected the request with HTTP {response.status_code}.",
        source=host,
        status_code=response.status_code,
    )


def _retry_delay(policy: RetryPolicy, retry_after_header: str | None, attempt: int) -> float:
    retry_after = _parse_retry_after(retry_after_header)
    if retry_after is not None:
        return min(retry_after, policy.retry_after_cap_seconds)
    return policy.delay(attempt)


async def _request[T](
    url: str,
    *,
    decode: Callable[[httpx.Response], T | None],
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float | None = None,
    retry: RetryPolicy | None = None,
    json_body: dict[str, Any] | None = None,
    form_body: dict[str, str] | None = None,
) -> T:
    """Fetch a URL, retrying dropped connections and 5xx/429.

    Decode returns the payload, or None when the body is unusable. Payload
    errors raise SourcePayloadError without retrying or marking the host down
    unless RetryPolicy.retry_payload_errors opts in. Retry overrides the process
    default, so a fallback chain can spend one attempt on a replaceable source.
    """
    state = http_state()
    policy = retry or state.retry
    host = _host_of(url)
    last_error = "unknown error"

    try:
        async with asyncio.timeout(state.deadline_seconds):
            for attempt in range(1, policy.max_num_attempts + 1):
                state.throttle.check(host)
                payload, failure = await _attempt_request(
                    state,
                    host,
                    url,
                    decode,
                    policy,
                    params=params,
                    headers=headers,
                    timeout=timeout,
                    json_body=json_body,
                    form_body=form_body,
                )
                if failure is None:
                    assert payload is not None
                    return payload
                last_error = failure.message
                if attempt < policy.max_num_attempts:
                    delay = _retry_delay(policy, failure.retry_after, attempt)
                    log.warning(
                        "%s failed (%s), retry %d/%d in %.1fs",
                        url,
                        last_error,
                        attempt,
                        policy.max_num_attempts - 1,
                        delay,
                    )
                    await asyncio.sleep(delay)
    except TimeoutError as exc:
        state.throttle.mark_down(host)
        raise SourceUnavailableError(
            f"{host} exceeded the {state.deadline_seconds:g}s request deadline.",
            source=host,
        ) from exc

    state.throttle.mark_down(host)
    tries = "1 attempt" if policy.max_num_attempts == 1 else f"{policy.max_num_attempts} attempts"
    raise SourceUnavailableError(
        f"{host} failed after {tries}: {last_error}.",
        source=host,
    )


async def send_json_request(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float | None = None,
    retry: RetryPolicy | None = None,
) -> dict[str, Any]:
    """GET a JSON object, retrying dropped connections and 5xx/429."""

    def decode(response: httpx.Response) -> dict[str, Any] | None:
        return _parse_json_body(response)

    return await _request(
        url, decode=decode, params=params, headers=headers, timeout=timeout, retry=retry
    )


async def send_text_request(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    encoding: str | None = None,
    timeout: float | None = None,
    retry: RetryPolicy | None = None,
) -> str:
    """GET a text/JS document, retrying dropped connections and 5xx/429."""

    def decode(response: httpx.Response) -> str | None:
        if not response.content:
            return None
        return (
            response.content.decode(encoding, "ignore")
            if encoding is not None and encoding != ""
            else response.text
        )

    return await _request(
        url, decode=decode, params=params, headers=headers, timeout=timeout, retry=retry
    )


def _merged_headers(headers: Mapping[str, str] | None) -> Mapping[str, str]:
    return {**DEFAULT_HEADERS, **headers} if headers is not None else DEFAULT_HEADERS


async def post_json(
    url: str,
    payload: Mapping[str, Any],
    headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """POST a JSON object, retrying dropped connections and 5xx/429."""

    def decode(response: httpx.Response) -> dict[str, Any] | None:
        return _parse_json_body(response)

    return await _request(
        url,
        decode=decode,
        headers=_merged_headers(headers),
        retry=_retry_override.get(),
        json_body=dict(payload),
    )


async def post_form_json(
    url: str,
    payload: Mapping[str, str],
    headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """POST an application/x-www-form-urlencoded form and decode a JSON object."""

    def decode(response: httpx.Response) -> dict[str, Any] | None:
        return _parse_json_body(response)

    return await _request(
        url,
        decode=decode,
        headers=_merged_headers(headers),
        retry=_retry_override.get(),
        form_body=dict(payload),
    )


def record_fallback_event(
    context: str,
    source: str,
    error: str,
    *,
    error_type: str | None = None,
) -> None:
    """Record one failover alert when an HTTP state is active."""
    try:
        state = http_state()
    except UpstreamError:
        return
    state.record_fallback(context, source, error, error_type=error_type)


async def get_json(
    url: str,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """GET a JSON document, adding source-specific headers when supplied."""
    return await send_json_request(
        url,
        params=params,
        headers=_merged_headers(headers),
        retry=_retry_override.get(),
    )


async def get_bytes(
    url: str,
    headers: Mapping[str, str] | None = None,
) -> bytes:
    """GET raw bytes (e.g. a PDF document), retrying transient transport errors."""

    def decode(response: httpx.Response) -> bytes | None:
        return response.content if response.content else None

    return await _request(
        url,
        decode=decode,
        headers=_merged_headers(headers),
        retry=_retry_override.get(),
    )


async def get_text(
    url: str,
    referer: str | None = None,
    encoding: str | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    params: Mapping[str, Any] | None = None,
) -> str:
    """GET a text/JS document, optionally adding a referer, query params and encoding."""
    merged = dict(_merged_headers(headers))
    if referer is not None and referer != "":
        merged["Referer"] = referer
    return await send_text_request(
        url,
        params=params,
        headers=merged,
        encoding=encoding,
        retry=_retry_override.get(),
    )


def _parse_json_body(response: httpx.Response) -> dict[str, Any] | None:
    """Decode a JSON object, tolerating JSONP-style ``(...)`` wrappers."""
    try:
        body = response.json()
    except ValueError:
        text = response.text.strip()
        if not (text.startswith("(") and text.endswith(")")):
            return None
        try:
            body = json.loads(text[1:-1])
        except ValueError:
            return None
    return body if isinstance(body, dict) else None


__all__ = [
    "DEFAULT_HEADERS",
    "FallbackEventRecord",
    "HostHealthSnapshot",
    "HostThrottle",
    "HttpState",
    "RetryPolicy",
    "clear_http_state",
    "fail_fast",
    "get_json",
    "get_text",
    "http_state",
    "open_http_state",
    "post_json",
    "send_json_request",
    "send_text_request",
    "set_http_state",
]
