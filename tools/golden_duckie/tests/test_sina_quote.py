"""Sina realtime quotes for futures, spot gold and crude oil (``nf_``/``hf_``).

``get_market_quote`` used to stop at EastMoney for these instruments: Tencent
has no symbol mapping, the A-share Sina adapter returns ``None``, and Yahoo
covers neither, so a ``push2`` outage left ``113.alm`` / ``122.XAU`` with no
fallback at all. ``hq.sinajs.cn`` answers for them; the field offsets are
field-position parsers, so they are pinned here.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from datetime import datetime as DateTime
from typing import Never

import httpx
import pytest

from golden_duckie.astock_data import quote
from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.astock_data.sources import sina
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.http import (
    HostThrottle,
    HttpState,
    clear_http_state,
    set_http_state,
)
from golden_duckie.core.types import MarketType, SecID

AL2702 = (
    "铝连续,113000,20625.000,20810.000,20515.000,0.000,20520.000,20530.000,"
    "20525.000,0.000,20805.000,7,4,216140.000,109096,沪,铝,2026-12-04,1,"
    ",,,,,,,,,20655.366,20515.000,1,20510.000,123"
)
XAU = (
    "3690.51,3733.270,3690.51,3690.86,3754.16,3689.31,11:41:00,3733.27,"
    "3735.00,0,0,0,2026-12-04,伦敦金（现货黄金）"
)


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    yield
    clear_http_state()


def install(payload: str) -> HttpState:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "hq.sinajs.cn" in str(request.url)
        body = f'var hq_str_nf_AL0="{payload}";' if "nf_" in str(request.url) else payload
        return httpx.Response(200, text=body)

    state = HttpState(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        throttle=HostThrottle(0, 0),
    )
    set_http_state(state)
    return state


def close(state: HttpState) -> None:
    clear_http_state()
    asyncio.run(state.client.aclose())


def test_domestic_contract_parses_ohlc_and_previous_settlement() -> None:
    snapshot = sina.build_futures_quote(SecID(MarketType.SHFE, "alm"), "nf_AL0", AL2702.split(","))

    assert snapshot.name == "铝连续"
    assert (snapshot.open, snapshot.high, snapshot.low) == (20625.0, 20810.0, 20515.0)
    assert snapshot.price == 20525.0
    assert snapshot.prev_close == 20805.0
    assert snapshot.change == -280.0
    assert snapshot.change_ratio == pytest.approx(-1.35e-2, abs=1e-4)
    assert snapshot.volume_lots == 109096
    assert snapshot.as_of == DateTime.fromisoformat("2026-12-04T11:30:00")
    assert snapshot.source == sina.SOURCE_KEY


def test_global_spot_parses_previous_close_and_open() -> None:
    snapshot = sina.build_futures_quote(
        SecID(MarketType.GLOBAL_SPOT, "XAU"), "hf_XAU", XAU.split(",")
    )

    assert snapshot.name == "伦敦金（现货黄金）"
    assert (snapshot.price, snapshot.prev_close) == (3690.51, 3733.27)
    assert snapshot.change == pytest.approx(-42.76, abs=1e-2)
    assert snapshot.open == 3735.0
    assert (snapshot.high, snapshot.low) == (3754.16, 3689.31)
    assert snapshot.volume_lots is None
    assert snapshot.as_of == DateTime.fromisoformat("2026-12-04T11:41:00")


def test_short_payload_is_rejected() -> None:
    with pytest.raises(GoldenDuckieError, match="expected 18"):
        sina.build_futures_quote(SecID(MarketType.SHFE, "alm"), "nf_AL0", ["铝连续", "113000"])
    with pytest.raises(GoldenDuckieError, match="expected 14"):
        sina.build_futures_quote(SecID(MarketType.GLOBAL_SPOT, "XAU"), "hf_XAU", ["3690.51", ""])


def test_fetch_reads_the_nf_symbol_for_a_contract_secid() -> None:
    state = install(AL2702)
    try:
        snapshot = asyncio.run(sina.fetch_futures_quote(SecID(MarketType.SHFE, "alm")))
    finally:
        close(state)

    assert snapshot is not None
    assert snapshot.price == 20525.0


def test_fetch_returns_none_for_unmapped_secids() -> None:
    assert asyncio.run(sina.fetch_futures_quote(SecID(MarketType.SH, "600219"))) is None


def test_quote_chain_falls_back_to_sina_futures(monkeypatch: pytest.MonkeyPatch) -> None:
    """A push2 outage must not leave 113.alm without a quote."""

    async def down(*args: object, **kwargs: object) -> Never:
        raise GoldenDuckieError("push2.eastmoney.com failed after 1 attempt")

    async def none(*args: object, **kwargs: object) -> QuotePayload | None:
        return None

    async def sina_ok(secid: SecID) -> QuotePayload:
        return sina.build_futures_quote(secid, "nf_AL0", AL2702.split(","))

    monkeypatch.setattr(quote.east_money, "fetch_quote", down)
    monkeypatch.setattr(quote.tencent, "fetch_quote", none)
    monkeypatch.setattr(quote.ths, "fetch_quote", none)
    monkeypatch.setattr(quote.sina, "fetch_quote", none)
    monkeypatch.setattr(quote.sina, "fetch_futures_quote", sina_ok)

    result = asyncio.run(quote.get_quote(SecID(MarketType.SHFE, "alm")))

    assert result.price == 20525.0
    assert result.source == sina.SOURCE_KEY
    assert result.secid == SecID(MarketType.SHFE, "alm")


def test_quote_chain_reports_every_source_that_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def make(name: str) -> Callable[[str], Awaitable[Never]]:
        async def boom(*args: object, **kwargs: object) -> Never:
            raise GoldenDuckieError(f"{name} failed")

        return boom

    for module, adapter in (
        (quote.east_money, "fetch_quote"),
        (quote.tencent, "fetch_quote"),
        (quote.ths, "fetch_quote"),
        (quote.sina, "fetch_quote"),
        (quote.sina, "fetch_futures_quote"),
        (quote.yahoo, "fetch_quote"),
    ):
        monkeypatch.setattr(module, adapter, make(adapter))

    with pytest.raises(GoldenDuckieError) as excinfo:
        asyncio.run(quote.get_quote(SecID(MarketType.SHFE, "alm")))

    message = str(excinfo.value)
    assert "east_money: fetch_quote failed" in message
    assert "sina-futures: fetch_futures_quote failed" in message
    assert "yahoo: fetch_quote failed" in message
