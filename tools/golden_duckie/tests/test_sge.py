"""SGE (上海黄金交易所) daily history for 上海金.

SGE is the first source for ``118.SHAU`` daily bars: its close is the official
settlement price, while EastMoney only mirrors the last tick. The chart payload
lists close *before* low and can carry blank rows, so both are pinned here.
"""

import asyncio
from collections.abc import Iterator
from datetime import date as Date
from typing import Any

import httpx
import pytest

from golden_duckie.astock_data import kline
from golden_duckie.astock_data.sources import sge
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.http import HostThrottle, HttpState, clear_http_state, set_http_state
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

CHART = {
    "time": [
        ["2026-12-01", 782.5, 779.99, 768.2, 786.0],
        ["2026-12-02", 784.0, 773.8, 766.51, 787.7],
        ["2026-12-03", 779.0, 786.0, 776.02, 791.0],
        ["", 0.0, 0.0, 0.0, 0.0],
    ]
}


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    yield
    clear_http_state()


def install(payload: dict[str, Any] | None = None) -> HttpState:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["instid"] == "Au99.99"
        return httpx.Response(200, json=payload or {})

    state = HttpState(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        throttle=HostThrottle(0, 0),
    )
    set_http_state(state)
    return state


def close(state: HttpState) -> None:
    clear_http_state()
    asyncio.run(state.client.aclose())


def test_history_maps_close_before_low() -> None:
    state = install(CHART)
    try:
        bars = asyncio.run(sge.fetch_gold_bars("Au99.99"))
    finally:
        close(state)

    assert len(bars) == 3, "the blank row is skipped"
    assert bars[-1].date == Date(2026, 12, 3)
    assert (bars[-1].open, bars[-1].close, bars[-1].low, bars[-1].high) == (
        779.0,
        786.0,
        776.02,
        791.0,
    )


def test_kline_payload_keeps_the_shared_contract_shape() -> None:
    state = install(CHART)
    try:
        data = asyncio.run(
            sge.fetch_kline(
                SecID(MarketType.SGE, "SHAU"), Period.DAILY, Adjust.FORWARD, 2, "上海金"
            )
        )
    finally:
        close(state)

    assert data["symbol_code"] == "Au99.99"
    assert data["source"] == "sge"
    assert data["estimated_amount"] is False
    rows = data["bars"]
    assert [
        (row.timestamp.isoformat(), row.open, row.close, row.high, row.low) for row in rows
    ] == [
        ("2026-12-02", 784.0, 773.8, 787.7, 766.51),
        ("2026-12-03", 779.0, 786.0, 791.0, 776.02),
    ]
    assert rows[0].volume == 0
    assert rows[1].amplitude == 1.9359e-2
    assert rows[1].change_ratio == 1.5766e-2
    assert rows[1].change == 12.2


def test_kline_rejects_unsupported_period_and_secid() -> None:
    with pytest.raises(GoldenDuckieError, match="daily bars only"):
        asyncio.run(
            sge.fetch_kline(SecID(MarketType.SGE, "SHAU"), Period.WEEKLY, Adjust.NONE, 5, "上海金")
        )
    with pytest.raises(GoldenDuckieError, match="no mapping"):
        asyncio.run(
            sge.fetch_kline(SecID(MarketType.SHFE, "aum"), Period.DAILY, Adjust.NONE, 5, "沪金")
        )


def test_sge_is_first_in_the_kline_chain_for_shau(monkeypatch: pytest.MonkeyPatch) -> None:
    """118.SHAU daily must not spend a request on EastMoney before SGE."""

    async def boom(*args: object, **kwargs: object) -> dict[str, Any]:
        raise AssertionError("the chain should not reach EastMoney")

    async def sge_ok(*args: object, **kwargs: object) -> dict[str, Any]:
        return {"klines": ["2026-12-03,779.0,786.0,791.0,776.02,0,,,,,0"], "source": "sge"}

    monkeypatch.setattr(kline.east_money, "fetch_kline", boom)
    monkeypatch.setattr(kline.sge, "fetch_kline", sge_ok)

    data = asyncio.run(
        kline._fetch_bars(SecID(MarketType.SGE, "SHAU"), Period.DAILY, Adjust.FORWARD, 5, "上海金")
    )
    assert data["source"] == "sge"


def test_intraday_shau_falls_back_to_the_quote_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """SGE has no intraday bars, so 5min must still go through EastMoney."""

    async def sge_never(*args: object, **kwargs: object) -> dict[str, Any]:
        raise AssertionError("SGE must not serve intraday bars")

    async def east_money_ok(*args: object, **kwargs: object) -> dict[str, Any]:
        return {
            "klines": ["2026-12-03 09:35:00,779.0,780.0,781.0,778.0,10,1e4"],
            "source": "east_money",
        }

    monkeypatch.setattr(kline.sge, "fetch_kline", sge_never)
    monkeypatch.setattr(kline.east_money, "fetch_kline", east_money_ok)

    data = asyncio.run(
        kline._fetch_bars(SecID(MarketType.SGE, "SHAU"), Period.MIN5, Adjust.NONE, 5, "上海金")
    )
    assert data["source"] == "east_money"
