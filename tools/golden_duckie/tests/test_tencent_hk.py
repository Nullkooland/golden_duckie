"""Tencent's Hong Kong mapping and its qfq/day honesty rule."""

import asyncio
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from golden_duckie.astock_data.sources import tencent
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.http import (
    HostThrottle,
    HttpState,
    clear_http_state,
    set_http_state,
)
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

DAY = [
    ["2026-12-01", "77.5", "77.9", "78.0", "77.0", "1000"],
    ["2026-12-02", "77.9", "78.2", "78.4", "77.6", "1200"],
]


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    yield
    clear_http_state()


def install(payload: dict[str, Any]) -> HttpState:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    state = HttpState(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        throttle=HostThrottle(0, 0),
    )
    set_http_state(state)
    return state


def close(state: HttpState) -> None:
    clear_http_state()
    asyncio.run(state.client.aclose())


def test_hk_secids_map_to_hk_symbols() -> None:
    assert tencent.format_secid_symbol(SecID(MarketType.HK_STOCK, "00941")) == "hk00941"
    assert tencent.format_secid_symbol(SecID(MarketType.HK_STOCK, "02714")) == "hk02714"


def test_hk_unadjusted_kline_uses_day() -> None:
    state = install({"data": {"hk00941": {"day": DAY}}})
    try:
        data = asyncio.run(
            tencent.fetch_kline(
                SecID(MarketType.HK_STOCK, "00941"), Period.DAILY, Adjust.NONE, 5, "中国移动"
            )
        )
    finally:
        close(state)

    assert data["source"] == "tencent"
    assert data["symbol_code"] == "00941"
    assert len(data["bars"]) == 2


def test_hk_qfq_without_qfqday_is_rejected() -> None:
    """Tencent returns only ``day`` for this HK symbol; don't store it as qfq."""
    state = install({"data": {"hk00941": {"day": DAY}}})
    try:
        with pytest.raises(GoldenDuckieError, match="unadjusted"):
            asyncio.run(
                tencent.fetch_kline(
                    SecID(MarketType.HK_STOCK, "00941"), Period.DAILY, Adjust.FORWARD, 5, "中国移动"
                )
            )
    finally:
        close(state)


def test_tencent_kline_rejects_non_positive_prices() -> None:
    state = install(
        {"data": {"hk00941": {"day": [["2026-12-01", "-1.0", "-2.0", "1.0", "1.0", "1000"]]}}}
    )
    try:
        with pytest.raises(GoldenDuckieError, match="non-positive"):
            asyncio.run(
                tencent.fetch_kline(
                    SecID(MarketType.HK_STOCK, "00941"), Period.DAILY, Adjust.NONE, 5, "中国移动"
                )
            )
    finally:
        close(state)
