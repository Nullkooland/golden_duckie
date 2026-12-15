"""Yahoo Finance source: symbol mapping, chart decoding and adjustment.

Every test is offline: ``httpx.MockTransport`` answers the chart request with a
trimmed payload. The endpoint itself is unreachable from some networks (Yahoo
answers 429 to datacenter IPs), so the decoder is pinned here instead.
"""

import asyncio
from collections.abc import Iterator
from typing import Any, Never

import httpx
import pytest

from golden_duckie.astock_data import contracts, kline, models
from golden_duckie.astock_data.sources import yahoo
from golden_duckie.astock_data.sources.yahoo import common as yahoo_common
from golden_duckie.core.errors import GoldenDuckieError, SourceUnavailableError
from golden_duckie.core.http import HostThrottle, HttpState, clear_http_state, set_http_state
from golden_duckie.core.types import Adjust, MarketType, Period, SecID


def chart_payload(
    *,
    yahoo_symbol: str = "000300.SS",
    timezone: str = "Asia/Shanghai",
    timestamps: list[int] | None = None,
    open_: list[float] | None = None,
    high: list[float] | None = None,
    low: list[float] | None = None,
    close: list[float] | None = None,
    volume: list[float | None] | None = None,
    adjclose: list[float | None] | None = None,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    timestamps = timestamps or [1764400000, 1764486400]
    open_ = open_ or [3950.0, 3995.0]
    high = high or [3970.0, 4020.0]
    low = low or [3940.0, 3985.0]
    close = close or [3960.0, 4005.0]
    volume = volume or [123_400_000, 56_780_000]
    adjclose = adjclose if adjclose is not None else [3920.0, 4005.0]
    return {
        "chart": {
            "result": [
                {
                    "meta": {
                        "symbol": yahoo_symbol,
                        "shortName": "沪深300",
                        "currency": "CNY",
                        "exchangeTimezoneName": timezone,
                        "regularMarketPrice": 4010.5,
                        "regularMarketTime": 1764500000,
                        "previousClose": 3960.0,
                        "chartPreviousClose": 3900.0,
                    },
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [
                            {
                                "open": open_,
                                "high": high,
                                "low": low,
                                "close": close,
                                "volume": volume,
                            }
                        ],
                        "adjclose": [{"adjclose": adjclose}],
                    },
                }
            ],
            "error": error,
        }
    }


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    yahoo_common._reset_state()
    yield
    yahoo_common._reset_state()
    clear_http_state()


def install(
    payload: dict[str, Any] | None, captured: list[httpx.Request] | None = None
) -> HttpState:
    def handler(request: httpx.Request) -> httpx.Response:
        if captured is not None:
            captured.append(request)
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


def test_symbol_mapping_covers_a_shares_and_known_instruments() -> None:
    assert yahoo.format_secid_symbol(SecID(MarketType.SH, "600519")) == "600519.SS"
    assert yahoo.format_secid_symbol(SecID(MarketType.SZ, "399001")) == "399001.SZ"
    assert yahoo.format_secid_symbol(SecID(MarketType.SZ, "920001")) == "920001.BJ"
    assert yahoo.format_secid_symbol(SecID(MarketType.SH, "000300")) == "000300.SS"
    assert yahoo.format_secid_symbol(SecID(MarketType.GLOBAL_INDEX, "HSI")) == "^HSI"
    assert yahoo.format_secid_symbol(SecID(MarketType.HK_INDEX, "HSTECH")) == "HSTECH.HK"
    assert yahoo.format_secid_symbol(SecID(MarketType.CSI, "930955")) == "930955.SS"
    assert yahoo.format_secid_symbol(SecID(MarketType.SH, "930955")) == "930955.SS"
    assert yahoo.format_secid_symbol(SecID(MarketType.US_TREASURY, "US10Y")) == "^TNX"
    assert yahoo.format_secid_symbol(SecID(MarketType.NYMEX, "CL00Y")) == "CL=F"


def test_symbol_mapping_skips_instruments_yahoo_does_not_cover() -> None:
    assert yahoo.format_secid_symbol(SecID(MarketType.SHFE, "aum")) is None
    assert yahoo.format_secid_symbol(SecID(MarketType.FX_FIXING, "USDCNYC")) is None
    assert yahoo.format_secid_symbol(SecID(MarketType.GLOBAL_SPOT, "XAU")) is None
    assert yahoo.format_secid_symbol(SecID(MarketType.CNAL_SPOT, "cuspot3")) is None


def test_daily_kline_is_forward_adjusted_and_volume_becomes_lots() -> None:
    state = install(chart_payload())
    try:
        data = asyncio.run(
            yahoo.fetch_kline(
                SecID(MarketType.SH, "000300"), Period.DAILY, Adjust.FORWARD, 5, "沪深300"
            )
        )
    finally:
        close(state)

    assert data["source"] == "yahoo"
    assert data["symbol_code"] == "000300"
    assert data["estimated_amount"] is True
    rows = data["bars"]
    assert [row.timestamp.isoformat() for row in rows] == ["2025-11-29", "2025-11-30"]
    # 3960 -> 3920, i.e. x0.98989...
    assert rows[0].close == pytest.approx(3920.0)
    assert rows[0].open == pytest.approx(3950.0 * 3920.0 / 3960.0)
    assert rows[0].volume == 1_234_000
    assert rows[0].change is None
    assert rows[1].change_ratio == pytest.approx(2.1684e-2, abs=1e-5)


def test_backward_adjustment_keeps_the_first_raw_price() -> None:
    state = install(chart_payload())
    try:
        data = asyncio.run(
            yahoo.fetch_kline(
                SecID(MarketType.SH, "000300"), Period.DAILY, Adjust.BACKWARD, 5, "沪深300"
            )
        )
    finally:
        close(state)

    rows = data["bars"]
    assert rows[0].close == pytest.approx(3960.0)
    assert rows[1].close == pytest.approx(4005.0 * 3960.0 / 3920.0)


def test_unadjusted_kline_uses_raw_ohlc() -> None:
    state = install(chart_payload())
    try:
        data = asyncio.run(
            yahoo.fetch_kline(
                SecID(MarketType.SH, "000300"), Period.DAILY, Adjust.NONE, 5, "沪深300"
            )
        )
    finally:
        close(state)

    rows = data["bars"]
    assert rows[0].close == 3960.0
    assert rows[0].open == 3950.0


def test_thirty_minute_bars_are_merged_from_fifteen_minute_bars() -> None:
    payload = chart_payload(
        timezone="America/New_York",
        timestamps=[1764486000, 1764486900, 1764487800, 1764488700],
        open_=[10.0, 11.0, 12.0, 13.0],
        high=[11.0, 12.0, 13.0, 14.0],
        low=[9.0, 10.0, 11.0, 12.0],
        close=[10.5, 11.5, 12.5, 13.5],
        volume=[100, 200, 300, 400],
        adjclose=[10.5, 11.5, 12.5, 13.5],
    )
    captured: list[httpx.Request] = []
    state = install(payload, captured)
    try:
        data = asyncio.run(
            yahoo.fetch_kline(
                SecID(MarketType.SH, "600519"), Period.MIN30, Adjust.NONE, 5, "贵州茅台"
            )
        )
    finally:
        close(state)

    assert captured[0].url.params["interval"] == "15m"
    rows = data["bars"]
    assert len(rows) == 2
    assert rows[0].open == 10.0
    assert rows[0].high == 12.0
    assert rows[0].low == 9.0
    assert rows[0].close == 11.5
    assert rows[0].volume == 3  # 100 + 200 shares -> 3 手
    assert rows[0].timestamp.isoformat() == "2025-11-30T15:00:00"
    assert rows[1].close == 13.5


def test_weekly_bars_are_resampled_and_labelled_by_last_trading_day() -> None:
    payload = chart_payload(
        timestamps=[1763967600, 1764313200, 1764572400, 1764918000],
        open_=[10.0, 11.0, 12.0, 13.0],
        high=[11.0, 12.0, 13.0, 14.0],
        low=[9.0, 10.0, 11.0, 12.0],
        close=[10.5, 11.5, 12.5, 13.5],
        volume=[100, 200, 300, 400],
        adjclose=[10.5, 11.5, 12.5, 13.5],
    )
    captured: list[httpx.Request] = []
    state = install(payload, captured)
    try:
        data = asyncio.run(
            yahoo.fetch_kline(
                SecID(MarketType.SH, "600519"), Period.WEEKLY, Adjust.NONE, 5, "贵州茅台"
            )
        )
    finally:
        close(state)

    assert captured[0].url.params["interval"] == "1d"
    rows = data["bars"]
    assert [row.timestamp.isoformat() for row in rows] == ["2025-11-28", "2025-12-05"]
    assert rows[0].open == 10.0
    assert rows[0].high == 12.0
    assert rows[0].low == 9.0
    assert rows[0].close == 11.5
    assert rows[0].volume == 3


def test_thirty_minute_buckets_keep_the_lunch_break_separate() -> None:
    from datetime import datetime as DateTime
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Asia/Shanghai")
    moments = [
        DateTime(2025, 11, 28, 11, 0, tzinfo=zone),
        DateTime(2025, 11, 28, 11, 15, tzinfo=zone),
        DateTime(2025, 11, 28, 11, 30, tzinfo=zone),
        DateTime(2025, 11, 28, 13, 0, tzinfo=zone),
        DateTime(2025, 11, 28, 13, 15, tzinfo=zone),
    ]
    payload = chart_payload(
        timestamps=[int(moment.timestamp()) for moment in moments],
        open_=[10.0, 11.0, 12.0, 13.0, 14.0],
        high=[11.0, 12.0, 13.0, 14.0, 15.0],
        low=[9.0, 10.0, 11.0, 12.0, 13.0],
        close=[10.5, 11.5, 12.5, 13.5, 14.5],
        volume=[100, 200, 50, 300, 400],
        adjclose=[10.5, 11.5, 12.5, 13.5, 14.5],
    )
    state = install(payload)
    try:
        data = asyncio.run(
            yahoo.fetch_kline(
                SecID(MarketType.SH, "600519"), Period.MIN30, Adjust.NONE, 10, "贵州茅台"
            )
        )
    finally:
        close(state)

    rows = data["bars"]
    assert [row.timestamp.strftime("%H:%M") for row in rows] == ["11:00", "11:30", "13:00"]
    assert rows[0].close == 11.5
    assert rows[0].volume == 3
    assert rows[1].close == 12.5
    assert rows[1].volume == 0
    assert rows[2].close == 14.5
    assert rows[2].volume == 7


def test_quote_uses_chart_meta_and_the_previous_bar() -> None:
    state = install(chart_payload())
    try:
        quote = asyncio.run(yahoo.fetch_quote(SecID(MarketType.SH, "000300")))
    finally:
        close(state)

    assert quote is not None
    assert quote.source == "yahoo"
    assert quote.price == 4010.5
    assert quote.prev_close == 3960.0
    assert quote.change == pytest.approx(50.5)
    assert quote.volume_lots == 567_800
    assert quote.as_of is not None and quote.as_of.isoformat().startswith("2025-11-30T")
    assert quote.open == 3995.0


def test_quote_falls_back_to_the_previous_bar_without_meta_close() -> None:
    payload = chart_payload()
    del payload["chart"]["result"][0]["meta"]["previousClose"]
    state = install(payload)
    try:
        quote = asyncio.run(yahoo.fetch_quote(SecID(MarketType.SH, "000300")))
    finally:
        close(state)

    assert quote is not None
    assert quote.prev_close == 3960.0


def test_quote_returns_none_when_uncovered() -> None:
    state = install(chart_payload())
    try:
        assert asyncio.run(yahoo.fetch_quote(SecID(MarketType.SHFE, "aum"))) is None
    finally:
        close(state)


def test_error_payload_becomes_a_readable_error() -> None:
    payload = chart_payload(error={"code": "Not Found", "description": "No data found"})
    state = install(payload)
    try:
        with pytest.raises(GoldenDuckieError, match="No data found"):
            asyncio.run(
                yahoo.fetch_kline(
                    SecID(MarketType.SH, "000300"), Period.DAILY, Adjust.NONE, 5, "沪深300"
                )
            )
    finally:
        close(state)


def test_upstream_failure_opens_a_circuit_breaker() -> None:
    from golden_duckie.core.errors import HostCoolingDownError
    from golden_duckie.core.http import fail_fast

    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="down")

    state = HttpState(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        throttle=HostThrottle(0, 0),
    )
    set_http_state(state)
    try:
        with pytest.raises(GoldenDuckieError), fail_fast():
            asyncio.run(yahoo.fetch_quote(SecID(MarketType.SH, "601899")))
        assert calls == 1
        # The second call must not touch the network while the breaker is open.
        with pytest.raises(HostCoolingDownError, match="skipped"):
            asyncio.run(yahoo.fetch_quote(SecID(MarketType.SH, "601899")))
        assert calls == 1
        yahoo_common._reset_state()
        with pytest.raises(GoldenDuckieError), fail_fast():
            asyncio.run(yahoo.fetch_quote(SecID(MarketType.SH, "601899")))
        assert calls == 2
    finally:
        close(state)


def test_yahoo_is_the_last_kline_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise SourceUnavailableError("down")

    async def yahoo_ok(*_args: object, **_kwargs: object) -> dict[str, Any]:
        return {"klines": ["2025-11-30,1.0,2.0,3.0,0.5,10,,,,"], "source": "yahoo"}

    for module, name in (
        (kline.sge, "fetch_kline"),
        (kline.sina, "fetch_kline"),
        (kline.sina, "fetch_futures_kline"),
        (kline.east_money, "fetch_kline"),
        (kline.tencent, "fetch_kline"),
        (kline.ths, "fetch_kline"),
        (kline.csi, "fetch_index_kline"),
        (kline.cni, "fetch_index_kline"),
    ):
        monkeypatch.setattr(module, name, boom)
    monkeypatch.setattr(kline.yahoo, "fetch_kline", yahoo_ok)

    data = asyncio.run(
        kline._fetch_bars(
            SecID(MarketType.SH, "600519"), Period.DAILY, Adjust.FORWARD, 5, "贵州茅台"
        )
    )
    assert data["source"] == "yahoo"


def _snapshot(secid: SecID, price: float = 4.2) -> contracts.QuotePayload:
    return contracts.QuotePayload(
        symbol_code=secid.code,
        name="x",
        price=price,
        change=0.1,
        change_ratio=2e-2,
        open=price - 0.1,
        high=price + 0.1,
        low=price - 0.2,
        prev_close=price - 0.1,
        limit_up=None,
        limit_down=None,
        avg_price=None,
        volume_lots=None,
        amount=None,
        turnover_rate=None,
        amplitude=None,
        volume_ratio=None,
        pe=None,
        pe_ttm=None,
        pb=None,
        total_market_cap=None,
        float_market_cap=None,
        as_of=None,
        source="yahoo",
    )


def test_snapshot_fills_instruments_no_tencent_source_covers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from golden_duckie.astock_data import market
    from golden_duckie.astock_data.models import SnapshotCategory

    async def east_money_down(*_args: object, **_kwargs: object) -> Never:
        raise SourceUnavailableError("down")

    async def tencent_empty(
        entries: list[models.Instrument], selected: list[models.SnapshotCategory]
    ) -> dict[str, models.SnapshotGroup]:
        del entries, selected
        return {}

    async def us10y_down() -> Never:
        raise GoldenDuckieError("down")

    async def yahoo_fills(secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        us10y = SecID(MarketType.US_TREASURY, "US10Y")
        assert us10y in secids
        return {us10y: _snapshot(us10y)}

    monkeypatch.setattr(market.east_money, "fetch_quotes", east_money_down)
    monkeypatch.setattr(market, "_fetch_tencent_snapshot_groups", tencent_empty)
    monkeypatch.setattr(market.east_money, "fetch_us_treasury_yield_latest", us10y_down)
    monkeypatch.setattr(market.yahoo, "fetch_quotes", yahoo_fills)

    result = asyncio.run(market.get_snapshot([SnapshotCategory.FX_BOND]))

    assert result.source.endswith("Yahoo Finance · push2 不可用")
    assert result.groups["fx_bond"].quotes[0].secid == SecID(MarketType.US_TREASURY, "US10Y")
    assert result.missing is not None


def test_quote_falls_back_to_yahoo_after_the_chinese_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from golden_duckie.astock_data import quote

    async def boom(*_args: object, **_kwargs: object) -> Never:
        raise SourceUnavailableError("down")

    async def yahoo_ok(secid: SecID) -> contracts.QuotePayload:
        return _snapshot(secid, price=1500.0)

    for module in (quote.east_money, quote.tencent, quote.ths, quote.sina):
        monkeypatch.setattr(module, "fetch_quote", boom)
    monkeypatch.setattr(quote.sina, "fetch_futures_quote", boom)
    monkeypatch.setattr(quote.yahoo, "fetch_quote", yahoo_ok)

    result = asyncio.run(quote.get_quote(SecID(MarketType.SH, "600519")))
    assert result.source == "yahoo"
    assert result.price == 1500.0


def test_oil_falls_back_to_yahoo_for_brent_and_wti(monkeypatch: pytest.MonkeyPatch) -> None:
    from golden_duckie.astock_data import oil
    from golden_duckie.astock_data.models import OilKey

    async def east_money_down(*_args: object, **_kwargs: object) -> Never:
        raise SourceUnavailableError("down")

    async def tencent_wti_only(secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        wti = SecID(MarketType.NYMEX, "CL00Y")
        assert wti in secids
        return {wti: _snapshot(wti, price=70.0)}

    async def yahoo_brent(secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        brent = SecID(MarketType.ICE, "B00Y")
        wti = SecID(MarketType.NYMEX, "CL00Y")
        assert brent in secids and wti not in secids
        return {brent: _snapshot(brent, price=74.0)}

    async def sina_none(_secid: SecID) -> None:
        return None

    monkeypatch.setattr(oil.east_money, "fetch_quotes", east_money_down)
    monkeypatch.setattr(oil.tencent, "fetch_futures_quotes", tencent_wti_only)
    monkeypatch.setattr(oil.sina, "fetch_futures_quote", sina_none)
    monkeypatch.setattr(oil.yahoo, "fetch_quotes", yahoo_brent)

    result = asyncio.run(oil.get_quotes([OilKey.BRENT, OilKey.WTI]))
    assert result.source == "腾讯行情 + Yahoo Finance · 东财不可用"
    assert [quote.secid for quote in result.quotes] == [
        SecID(MarketType.NYMEX, "CL00Y"),
        SecID(MarketType.ICE, "B00Y"),
    ]
    assert result.note == ""
