"""HTTP transport: retry policy, error mapping and per-host cooldown.

Nothing here touches the network: ``httpx.MockTransport`` answers every request.
"""

import asyncio
import contextvars
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from golden_duckie.core.errors import (
    HostCoolingDownError,
    SourcePayloadError,
    SourceUnavailableError,
    UpstreamError,
)
from golden_duckie.core.http import (
    HostThrottle,
    HttpState,
    RetryPolicy,
    _parse_retry_after,
    clear_http_state,
    http_state,
    open_http_state,
    send_json_request,
    send_text_request,
    set_http_state,
)


class Recorder:
    """An httpx handler that returns queued responses and counts calls."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return self.responses[min(self.calls, len(self.responses)) - 1]


@pytest.fixture
def handler() -> Recorder:
    return Recorder()


@pytest.fixture
def installed(handler: Recorder) -> Iterator[HttpState]:
    state = HttpState(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        throttle=HostThrottle(min_interval_seconds=0, cooldown_seconds=60),
        retry=RetryPolicy(max_num_attempts=3, delays=(0, 0)),
    )
    set_http_state(state)
    yield state
    clear_http_state()
    asyncio.run(state.client.aclose())


def get(url: str = "https://example.test/api") -> dict[str, Any]:
    return asyncio.run(send_json_request(url))


def test_success_returns_the_json_object(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [httpx.Response(200, json={"ok": True})]
    assert get() == {"ok": True}
    assert handler.calls == 1


def test_server_error_is_retried(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [
        httpx.Response(500, text="boom"),
        httpx.Response(200, json={"ok": True}),
    ]
    assert get() == {"ok": True}
    assert handler.calls == 2


def test_persistent_failure_raises_data_source_error(
    installed: HttpState, handler: Recorder
) -> None:
    handler.responses = [httpx.Response(503, text="down")]
    with pytest.raises(SourceUnavailableError, match="failed after 3 attempts"):
        get()
    assert handler.calls == 3


def test_client_error_is_not_retried(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [httpx.Response(404, text="nope")]
    with pytest.raises(UpstreamError, match="HTTP 404"):
        get()
    assert handler.calls == 1


def test_non_json_body_is_a_payload_error_without_retry(
    installed: HttpState, handler: Recorder
) -> None:
    handler.responses = [httpx.Response(200, text="<html>not json</html>")]
    with pytest.raises(SourcePayloadError):
        get()
    assert handler.calls == 1


def test_payload_errors_do_not_mark_the_host_down(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [httpx.Response(200, text="<html>not json</html>")] * 4
    for _ in range(3):
        with pytest.raises(SourcePayloadError):
            get()
    installed.throttle.check("example.test")
    assert handler.calls == 3


def test_retry_after_zero_is_honoured(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [
        httpx.Response(429, headers={"Retry-After": "0"}, text="slow down"),
        httpx.Response(200, json={"ok": True}),
    ]
    assert get() == {"ok": True}
    assert handler.calls == 2


def test_parse_retry_after_seconds_and_invalid_values() -> None:
    assert _parse_retry_after("2.5") == 2.5
    assert _parse_retry_after("0") == 0.0
    assert _parse_retry_after("not-a-date") is None
    assert _parse_retry_after(None) is None


def test_jsonp_wrapper_is_accepted(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [httpx.Response(200, text='({"ok": true})')]
    assert get() == {"ok": True}


def test_text_request_honours_the_encoding(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [httpx.Response(200, content="紫金矿业".encode("gbk"))]
    text = asyncio.run(send_text_request("https://example.test/x", encoding="gbk"))
    assert text == "紫金矿业"


def test_once_policy_spends_a_single_attempt(installed: HttpState, handler: Recorder) -> None:
    handler.responses = [httpx.Response(500, text="down")]
    with pytest.raises(SourceUnavailableError, match="1 attempt"):
        asyncio.run(send_json_request("https://example.test/api", retry=RetryPolicy.once()))
    assert handler.calls == 1


def test_fail_fast_only_covers_its_block(installed: HttpState, handler: Recorder) -> None:
    from golden_duckie.core.http import fail_fast, get_json

    handler.responses = [httpx.Response(500, text="down")]
    with pytest.raises(SourceUnavailableError), fail_fast():
        asyncio.run(get_json("https://example.test/x"))
    assert handler.calls == 1, "inside fail_fast: one attempt"

    with pytest.raises(SourceUnavailableError):
        asyncio.run(get_json("https://example.test/x"))
    assert handler.calls == 4, "outside fail_fast: the default three attempts"


def test_failed_host_cools_down_after_repeated_failures(
    installed: HttpState, handler: Recorder
) -> None:
    throttle = installed.throttle
    for _ in range(3):
        throttle.mark_down("example.test")
    with pytest.raises(HostCoolingDownError, match="cooling down"):
        throttle.check("example.test")

    throttle.mark_ok("example.test")
    throttle.check("example.test")  # no raise


def test_other_hosts_are_unaffected_by_a_cooldown(installed: HttpState) -> None:
    installed.throttle.mark_down("a.test")
    installed.throttle.mark_down("a.test")
    installed.throttle.mark_down("a.test")
    installed.throttle.check("b.test")


def test_host_slots_pace_start_times_without_serializing(installed: HttpState) -> None:
    import time

    throttle = HostThrottle(min_interval_seconds=5e-2, cooldown_seconds=60)

    async def reserve() -> tuple[float, float]:
        starts: list[float] = []

        async def one() -> None:
            await throttle.wait_for_slot("example.test")
            starts.append(time.monotonic())

        await asyncio.gather(one(), one())
        return starts[0], starts[1]

    first, second = asyncio.run(reserve())
    assert abs(second - first) >= 4e-2


def test_open_http_state_survives_a_context_snapshot_without_contextvar() -> None:
    before_lifespan = contextvars.copy_context()

    async def scenario() -> None:
        async with open_http_state() as state:
            assert before_lifespan.run(http_state) is state
        with pytest.raises(UpstreamError, match="not initialised"):
            before_lifespan.run(http_state)

    asyncio.run(scenario())
