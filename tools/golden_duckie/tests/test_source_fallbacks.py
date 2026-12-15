"""Fallback sources added for beta / NOPAT / ROIC / WACC inputs."""

import asyncio
from collections.abc import Iterator
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path
from typing import Any

import pytest

from golden_duckie.astock_data import treasury
from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BalanceSheetDetailRow,
    FinancialReport,
    KlineBar,
    TreasuryYield,
)
from golden_duckie.astock_data.sources import china_bond, cni, csi, east_money, sina, ths
from golden_duckie.astock_data.stock import financials
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.parse import CN_TZ
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

SECID = SecID(MarketType.SH, "600941")


@pytest.fixture(autouse=True)
def _isolated_financial_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path / "data"))
    reset_settings_cache()
    yield
    reset_settings_cache()


def test_ths_kline_parses_adjusted_bars_and_volume_lots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stamp1 = int(DateTime(2026, 12, 22, tzinfo=CN_TZ).timestamp() * 1000)
    stamp2 = int(DateTime(2026, 12, 23, tzinfo=CN_TZ).timestamp() * 1000)
    payload = {
        "status_code": 0,
        "data": {
            "quote_data": [
                {
                    "code": "600941",
                    "market": "17",
                    "data_fields": ["1", "7", "8", "9", "11", "13", "19"],
                    "value": [
                        [stamp1, 104.3, 105.72, 104.06, 104.7, 10000000, 1.0e9],
                        [stamp2, 104.7, 106.0, 104.0, 105.63, 11029474, 1.158e9],
                    ],
                }
            ]
        },
    }

    async def fake_post(
        url: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        assert url == ths.THS_KLINE_URL
        assert body["time_period"] == "day_1"
        assert body["adjust_type"] == "forward"
        assert headers is not None and "10jqka" in headers["Referer"]
        return payload

    monkeypatch.setattr(ths.kline, "post_json", fake_post)
    result = asyncio.run(ths.fetch_kline(SECID, Period.DAILY, Adjust.FORWARD, 2, "中国移动"))
    assert result["source"] == "ths"
    assert result["estimated_amount"] is False
    assert len(result["bars"]) == 2
    latest = result["bars"][1]
    assert latest.timestamp == Date(2026, 12, 23)
    assert latest.close == pytest.approx(105.63)
    assert latest.volume == 110295
    assert latest.amount == pytest.approx(1.158e9)
    assert latest.change == pytest.approx(0.93)
    assert latest.change_ratio == pytest.approx(8.883e-3, abs=1e-5)
    assert latest.turnover_rate is None


def test_ths_supports_kline_excludes_unsupported_symbols() -> None:
    assert ths.supports_kline(SECID, Period.DAILY, Adjust.FORWARD)
    assert ths.supports_kline(SecID(MarketType.SH, "000300"), Period.DAILY, Adjust.NONE)
    assert ths.supports_kline(SecID(MarketType.SZ, "159915"), Period.MIN5, Adjust.NONE)
    assert not ths.supports_kline(SecID(MarketType.SZ, "980017"), Period.DAILY, Adjust.NONE)
    assert not ths.supports_kline(SecID(MarketType.SZ, "920002"), Period.DAILY, Adjust.NONE)
    assert not ths.supports_kline(SecID(MarketType.SZ, "830799"), Period.DAILY, Adjust.NONE)
    assert not ths.supports_kline(SecID(MarketType.SH, "000300"), Period.DAILY, Adjust.FORWARD)
    assert not ths.supports_kline(SecID(MarketType.CSI, "930955"), Period.DAILY, Adjust.NONE)


def test_ths_kline_rejects_non_positive_adjusted_prices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "status_code": 0,
        "data": {
            "quote_data": [
                {
                    "code": "600941",
                    "market": "17",
                    "data_fields": ["1", "7", "8", "9", "11", "13", "19"],
                    "value": [[1735000000000, 1.0, 1.0, 1.0, -2.0, 100, 100.0]],
                }
            ]
        },
    }

    async def fake_post(
        _url: str, _body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        assert headers is not None
        return payload

    monkeypatch.setattr(ths.kline, "post_json", fake_post)
    with pytest.raises(GoldenDuckieError, match="non-positive"):
        asyncio.run(ths.fetch_kline(SECID, Period.DAILY, Adjust.FORWARD, 1, "中国移动"))


def test_csi_official_index_kline(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get_json(
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        assert url == csi.CSI_INDEX_URL
        assert params is not None and params["indexCode"] == "000300"
        assert headers is not None and "csindex" in headers["Referer"]
        return {
            "code": "200",
            "data": [
                {
                    "indexCode": "000300",
                    "indexNameCn": "沪深300",
                    "tradeDate": "20261223",
                    "open": 3948.95,
                    "high": 3964.73,
                    "low": 3915.95,
                    "close": 3929.45,
                    "changePct": -0.68,
                    "change": -27.1,
                    "tradingVol": 14492767400.0,
                    "tradingValue": 3660.23,
                }
            ],
        }

    monkeypatch.setattr(csi, "get_json", fake_get_json)
    monkeypatch.setattr(csi, "get_date_cn", lambda: Date(2026, 12, 24))
    result = asyncio.run(
        csi.fetch_index_kline(
            SecID(MarketType.SH, "000300"),
            Period.DAILY,
            Adjust.NONE,
            10,
            "沪深300",
        )
    )
    assert result["source"] == "csi"
    row = result["bars"][0]
    assert row.timestamp == Date(2026, 12, 23)
    assert row.close == pytest.approx(3929.45)
    assert row.volume == 14492767400
    assert row.amount == pytest.approx(3660.23 * 1e8)
    assert row.change_ratio == pytest.approx(-6.8e-3)
    assert csi.supports_kline(SecID(MarketType.CSI, "930955"), Period.DAILY, Adjust.NONE)


def test_cni_official_index_kline(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get_json(
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        assert url == cni.CNI_INDEX_URL
        assert params is not None and params["indexCode"] == "399001"
        assert headers is not None and "cnindex" in headers["Referer"]
        return {
            "code": 200,
            "data": {
                "indexCode": "399001",
                "indexName": "深证成指",
                "item": list(cni.CNI_FIELDS),
                "data": [
                    [
                        "2026-12-23",
                        13000.0,
                        13100.0,
                        12900.0,
                        12850.0,
                        13050.0,
                        50.0,
                        "0.38%",
                        12.34,
                        5678.0,
                        13000.0,
                    ]
                ],
            },
        }

    monkeypatch.setattr(cni, "get_json", fake_get_json)
    monkeypatch.setattr(cni, "get_date_cn", lambda: Date(2026, 12, 24))
    result = asyncio.run(
        cni.fetch_index_kline(
            SecID(MarketType.SZ, "399001"),
            Period.DAILY,
            Adjust.NONE,
            10,
            "深证成指",
        )
    )
    row = result["bars"][0]
    assert result["source"] == "cni"
    assert row.close == pytest.approx(13050.0)
    assert row.volume == 5_678_000_000
    assert row.amount == pytest.approx(12.34 * 1e8)
    assert row.change_ratio == pytest.approx(3.8e-3)


def test_china_bond_html_parse_and_latest_yield(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = (
        "<table>"
        "<tr><th>曲线名称</th><th>日期</th><th>3月</th><th>6月</th><th>1年</th>"
        "<th>3年</th><th>5年</th><th>7年</th><th>10年</th><th>30年</th></tr>"
        "<tr><td>中债国债收益率曲线</td><td>2026-12-23</td><td>1.1</td><td>1.2</td>"
        "<td>1.3</td><td>1.4</td><td>1.5</td><td>1.6</td><td>1.52</td><td>1.98</td></tr>"
        "</table>"
    )
    rows = china_bond._parse_china_bond_html(html, start=Date(2026, 12, 1), end=Date(2026, 12, 31))
    assert len(rows) == 1
    assert rows[0].date == Date(2026, 12, 23)
    assert rows[0].y10 == pytest.approx(1.52e-2)
    assert rows[0].y5 == pytest.approx(1.5e-2)
    assert rows[0].y30 == pytest.approx(1.98e-2)

    async def fake_get_text(
        _url: str, referer: str | None = None, encoding: str | None = None
    ) -> str:
        assert referer is not None and "chinabond" in referer
        assert encoding is None
        return html

    monkeypatch.setattr(china_bond, "get_text", fake_get_text)
    monkeypatch.setattr(china_bond, "get_date_cn", lambda: Date(2026, 12, 24))
    result = asyncio.run(china_bond.fetch_treasury_yield())
    assert result.source == "china_bond"
    assert result.date == Date(2026, 12, 23)
    assert result.y10 == pytest.approx(1.52e-2)
    assert result.y2 is None
    assert result.spread_10y_2y is None


def test_financial_report_falls_back_to_sina(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_east_money(_secid: SecID, _periods: int = 8) -> FinancialReport:
        raise GoldenDuckieError("east_money down")

    sentinel = FinancialReport(
        ok=True,
        secid=SECID,
        name=None,
        industry=None,
        unit="CNY",
        num_rows=0,
        summary=[],
        income=[],
        balance=[],
        cashflow=[],
        source="sina",
    )

    async def fake_sina(_secid: SecID, _periods: int = 8) -> FinancialReport:
        return sentinel

    monkeypatch.setattr(east_money, "fetch_financial_report", fake_east_money)
    monkeypatch.setattr(sina, "fetch_financial_report", fake_sina)
    result = asyncio.run(financials.get_report(SECID, periods=4))
    assert result is sentinel
    assert result.source == "sina"


def test_balance_detail_falls_back_to_sina(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_east_money(_secid: SecID, _periods: int = 8) -> BalanceDetail:
        raise GoldenDuckieError("east_money down")

    sentinel = BalanceDetail(
        ok=True,
        secid=SECID,
        name=None,
        unit="CNY",
        num_rows=0,
        rows=[],
        source="sina",
    )

    async def fake_sina(_secid: SecID, _periods: int = 8) -> BalanceDetail:
        return sentinel

    monkeypatch.setattr(east_money, "fetch_balance_detail", fake_east_money)
    monkeypatch.setattr(sina, "fetch_balance_detail", fake_sina)
    result = asyncio.run(financials.get_balance_detail(SECID, periods=4))
    assert result is sentinel
    assert result.source == "sina"


def test_sina_financial_mapping_uses_parent_profit_and_debt_items() -> None:
    period = Date(2026, 9, 30)
    values = {
        "营业总收入": 780.0,
        "营业成本": 553.0,
        "营业利润": 131.0,
        "利润总额": 133.0,
        "所得税费用": 27.0,
        "净利润": 106.0,
        "归属于母公司所有者的净利润": 106.2,
        "少数股东损益": -0.2,
        "财务费用": -1.19,
        "投资收益": 17.3,
        "资产总计": 2113.0,
        "负债合计": 713.0,
        "所有者权益(或股东权益)合计": 1400.0,
        "货币资金": 1962.0,
        "短期借款": 10.0,
        "长期借款": 50.0,
        "一年内到期的非流动负债": 20.0,
        "应付债券": 30.0,
        "租赁负债": 5.0,
    }
    income = sina.financials._sina_income_row(period, values, {})
    assert income.revenue == 780.0
    assert income.net_profit == 106.2
    assert income.net_profit_total == 106.0
    assert income.minority_interest_income == -0.2
    detail = sina.financials._sina_balance_detail_row(period, values)
    assert isinstance(detail, BalanceSheetDetailRow)
    assert detail.interest_bearing_debt == pytest.approx(115.0)
    assert detail.net_debt == pytest.approx(115.0 - 1962.0)


def test_treasury_falls_back_to_china_bond(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_east_money() -> TreasuryYield:
        raise GoldenDuckieError("east_money down")

    sentinel = TreasuryYield(
        ok=True,
        source="china_bond",
        date=Date(2026, 12, 23),
        y2=None,
        y5=1.5e-2,
        y10=1.52e-2,
        y30=1.98e-2,
        spread_10y_2y=None,
    )

    async def fake_china_bond() -> TreasuryYield:
        return sentinel

    monkeypatch.setattr(east_money, "fetch_cn_treasury_yield", fake_east_money)
    monkeypatch.setattr(china_bond, "fetch_treasury_yield", fake_china_bond)
    result = asyncio.run(treasury.get_yield())
    assert result is sentinel
    assert result.source == "china_bond"


def test_treasury_history_falls_back_to_china_bond(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from golden_duckie.astock_data.models import TreasuryYieldPoint

    async def fake_east_money(
        _start_date: Date | None = None, *, max_num_pages: int = 20
    ) -> list[TreasuryYieldPoint]:
        assert max_num_pages == 20
        raise GoldenDuckieError("east_money down")

    async def fake_china_bond(
        start_date: Date | None = None, _end_date: Date | None = None
    ) -> list[TreasuryYieldPoint]:
        assert start_date == Date(2026, 1, 1)
        return [TreasuryYieldPoint(date=Date(2026, 12, 23), y10=1.52e-2)]

    monkeypatch.setattr(east_money, "fetch_cn_treasury_yield_history", fake_east_money)
    monkeypatch.setattr(china_bond, "fetch_yield_history", fake_china_bond)
    history = asyncio.run(treasury.get_yield_history(Date(2026, 1, 1)))
    assert history.num_points == 1
    assert history.points[0].y10 == pytest.approx(1.52e-2)


def test_treasury_history_carries_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from golden_duckie.astock_data.models import TreasuryYieldPoint

    async def fake_east_money(
        _start_date: Date | None = None, *, max_num_pages: int = 20
    ) -> list[TreasuryYieldPoint]:
        assert max_num_pages == 20
        return [TreasuryYieldPoint(date=Date(2026, 12, 23), y10=1.52e-2)]

    monkeypatch.setattr(east_money, "fetch_cn_treasury_yield_history", fake_east_money)
    history = asyncio.run(treasury.get_yield_history(Date(2026, 12, 1), max_num_pages=20))
    assert history.source == "east_money"
    assert history.num_points == 1
    assert history.start_date == Date(2026, 12, 23)
    assert history.points[0].y10 == pytest.approx(1.52e-2)
    assert "中国 10Y 国债收益率历史" in history.markdown


def test_fetch_csi_index_pe_history(monkeypatch: pytest.MonkeyPatch) -> None:
    from golden_duckie.astock_data.models import IndexPePoint

    async def fake_get_json(
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        assert url == csi.CSI_INDEX_URL
        assert params is not None and params["indexCode"] == "000300"
        assert headers is not None and "csindex" in headers["Referer"]
        return {
            "code": "200",
            "data": [
                {
                    "indexCode": "000300",
                    "tradeDate": "20261223",
                    "close": 3929.45,
                    "peg": 13.08,
                }
            ],
        }

    monkeypatch.setattr(csi, "get_json", fake_get_json)
    monkeypatch.setattr(csi, "get_date_cn", lambda: Date(2026, 12, 24))
    rows = asyncio.run(
        csi.fetch_index_pe_history(
            "000300", start_date=Date(2026, 12, 1), end_date=Date(2026, 12, 24)
        )
    )
    assert len(rows) == 1
    assert isinstance(rows[0], IndexPePoint)
    assert rows[0].date == Date(2026, 12, 23)
    assert rows[0].pe_ttm == pytest.approx(13.08)
    assert rows[0].close == pytest.approx(3929.45)


def _quote_snapshot(name: str) -> QuotePayload:
    return QuotePayload(
        symbol_code="600941",
        name=name,
        price=104.7,
        change=0.5,
        change_ratio=5e-3,
        open=104.3,
        high=105.72,
        low=104.06,
        prev_close=104.2,
        limit_up=None,
        limit_down=None,
        avg_price=None,
        volume_lots=1000,
        amount=1.0e6,
        turnover_rate=None,
        amplitude=None,
        volume_ratio=None,
        pe=None,
        pe_ttm=None,
        pb=None,
        total_market_cap=None,
        float_market_cap=None,
        as_of=None,
        source="ths",
    )


def test_ths_kline_name_is_enriched_from_quote(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from golden_duckie.astock_data import kline

    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path / "data"))
    reset_settings_cache()
    try:
        row = KlineBar(
            timestamp=Date(2026, 12, 23),
            open=104.3,
            high=105.72,
            low=104.06,
            close=104.7,
            volume=100000,
            amount=1.0e9,
            amplitude=1.6e-2,
            change_ratio=5e-3,
            change=0.5,
            turnover_rate=None,
        )

        async def fake_bars(*_args: object, **_kwargs: object) -> dict[str, Any]:
            return {
                "symbol_code": "600941",
                "name": None,
                "bars": [row],
                "source": "ths",
                "estimated_amount": False,
            }

        async def fake_quote(_secid: SecID) -> QuotePayload:
            return _quote_snapshot("中国移动")

        monkeypatch.setattr(kline, "_fetch_bars", fake_bars)
        monkeypatch.setattr(kline.ths, "fetch_quote", fake_quote)
        result = asyncio.run(kline.get_series(SECID, Period.DAILY, 1, Adjust.FORWARD))
        assert result.source == "ths"
        assert result.name == "中国移动"
        frame = kline.load_local_frame(SECID)
        assert frame["name"].to_list() == ["中国移动"]
    finally:
        reset_settings_cache()
