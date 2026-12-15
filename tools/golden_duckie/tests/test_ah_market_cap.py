import asyncio
from datetime import date
from typing import Any

import pytest

from golden_duckie.astock_data import quote
from golden_duckie.astock_data.sources import east_money, sina
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.types import MarketType, SecID


def test_fetch_index_constituents(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {
        1: {
            "result": {
                "count": 2,
                "data": [
                    {
                        "INDEX_NAME": "沪深300",
                        "SECURITY_CODE": "600941",
                        "SECURITY_NAME_ABBR": "中国移动",
                        "TRADE_DATE": "2026-12-14 00:00:00",
                    }
                ],
            }
        },
        2: {
            "result": {
                "count": 2,
                "data": [
                    {
                        "INDEX_NAME": "沪深300",
                        "SECURITY_CODE": "000001",
                        "SECURITY_NAME_ABBR": "平安银行",
                        "TRADE_DATE": "2026-12-14 00:00:00",
                    }
                ],
            }
        },
    }

    async def fake_get_json(_url: str, _params: dict[str, Any] | None = None) -> dict[str, Any]:
        page = int((_params or {}).get("pageNumber", "1"))
        return pages.get(page, {"result": {"count": 2, "data": []}})

    monkeypatch.setattr(east_money.transport, "_get_json", fake_get_json)
    result = asyncio.run(east_money.fetch_index_constituents("000300"))
    assert result.ok is True
    assert result.index_name == "沪深300"
    assert result.num_constituents == 2
    assert [str(row.secid) for row in result.constituents] == ["1.600941", "0.000001"]


def test_fetch_company_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_datacenter(
        report: str,
        *,
        columns: str = "ALL",
        filter_expr: str | None = None,
        sort: tuple[str, str] = ("UPDATE_DATE", "-1"),
        limit: int = 50,
        _quote_columns: str | None = None,
    ) -> list[dict[str, Any]]:
        assert report == "RPT_F10_BASIC_ORGINFO"
        assert columns == "ALL"
        assert filter_expr is not None and "600941" in filter_expr
        assert sort == ("SECURITY_CODE", "1")
        assert limit == 1
        return [
            {
                "SECURITY_NAME_ABBR": "中国移动",
                "EM2016": "信息技术-通信运营-通信运营",
                "INDUSTRYCSRC1": "信息传输、软件和信息技术服务业",
                "BOARD_NAME_LEVEL": "通信-通信服务-电信运营商",
                "LISTING_DATE": "2022-01-05 00:00:00",
            }
        ]

    monkeypatch.setattr(east_money.transport, "_get_datacenter", fake_datacenter)
    result = asyncio.run(east_money.fetch_company_profile(SecID(MarketType.SH, "600941")))
    assert result.ok is True
    assert result.name == "中国移动"
    assert result.em2016 == "信息技术-通信运营-通信运营"
    assert result.board_name_level == "通信-通信服务-电信运营商"
    assert result.listing_date == date(2022, 1, 5)


def test_fetch_equity_structure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_datacenter(
        report: str,
        *,
        columns: str = "ALL",
        filter_expr: str | None = None,
        sort: tuple[str, str] = ("UPDATE_DATE", "-1"),
        limit: int = 50,
        _quote_columns: str | None = None,
    ) -> list[dict[str, Any]]:
        assert report == "RPT_F10_EH_EQUITY"
        assert columns == "ALL"
        assert filter_expr is not None and "600941" in filter_expr
        assert sort == ("END_DATE", "-1")
        assert limit == 1
        return [
            {
                "END_DATE": "2026-11-30 00:00:00",
                "CHANGE_REASON": "自主行权",
                "TOTAL_SHARES": 21707718514,
                "TOTAL_A_SHARES": 902767867,
                "LISTED_A_SHARES": 902767867,
                "H_FREE_SHARE": 20804950647,
            }
        ]

    monkeypatch.setattr(east_money.transport, "_get_datacenter", fake_datacenter)
    result = asyncio.run(east_money.fetch_equity_structure(SecID(MarketType.SH, "600941")))
    assert result.ok is True
    assert result.end_date == date(2026, 11, 30)
    assert result.total_shares == pytest.approx(21707718514)
    assert result.total_a_shares == pytest.approx(902767867)
    assert result.listed_a_shares == pytest.approx(902767867)
    assert result.h_free_shares == pytest.approx(20804950647)


def test_fetch_equity_structure_history(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_datacenter(
        report: str,
        *,
        columns: str = "ALL",
        filter_expr: str | None = None,
        sort: tuple[str, str] = ("UPDATE_DATE", "-1"),
        limit: int = 50,
        _quote_columns: str | None = None,
    ) -> list[dict[str, Any]]:
        assert report == "RPT_F10_EH_EQUITY"
        assert columns == "ALL"
        assert filter_expr is not None and "600941" in filter_expr
        assert sort == ("END_DATE", "-1")
        assert limit == 2
        return [
            {
                "END_DATE": "2026-11-30 00:00:00",
                "CHANGE_REASON": "自主行权",
                "TOTAL_SHARES": 21707718514,
                "TOTAL_A_SHARES": 902767867,
                "LISTED_A_SHARES": 902767867,
                "H_FREE_SHARE": 20804950647,
            },
            {
                "END_DATE": "2026-06-30 00:00:00",
                "CHANGE_REASON": "定期报告",
                "TOTAL_SHARES": 21600000000,
                "TOTAL_A_SHARES": 800000000,
                "LISTED_A_SHARES": 800000000,
                "H_FREE_SHARE": 20800000000,
            },
        ]

    monkeypatch.setattr(east_money.transport, "_get_datacenter", fake_datacenter)
    rows = asyncio.run(
        east_money.fetch_equity_structure_history(SecID(MarketType.SH, "600941"), periods=2)
    )
    assert len(rows) == 2
    assert rows[0].end_date == date(2026, 11, 30)
    assert rows[1].total_shares == pytest.approx(21600000000)


def test_fetch_hkd_cny_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get_json(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert "kline/get" in url
        assert params is not None and params["secid"] == "120.HKDCNYC"
        return {
            "data": {
                "klines": [
                    "2026-12-22,0.8563,0.8563,0.8563,0.8563,0",
                    "2026-12-23,0.8563,0.8564,0.8564,0.8563,0",
                ]
            }
        }

    monkeypatch.setattr(east_money.transport, "_get_json", fake_get_json)
    result = asyncio.run(east_money.fetch_hkd_cny_rate())
    assert result.ok is True
    assert result.source == "east_money"
    assert result.date == date(2026, 12, 23)
    assert result.rate == pytest.approx(0.8564)


def test_fetch_hkd_cny_rate_sina_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail_json(_url: str, _params: dict[str, Any] | None = None) -> dict[str, Any]:
        raise GoldenDuckieError("upstream down")

    async def fake_text(
        url: str, *, referer: str | None = None, encoding: str | None = None
    ) -> str:
        assert referer is not None or encoding is not None
        assert "fx_shkdcny" in url
        return (
            'var hq_str_fx_shkdcny="21:42:54,0.8554978570,0.8554978570,'
            "0.8562450231,12.8,0.8562,0.8563,0.8550,0.8554,港元兑人民币,"
            '-0.0873,-0.0007,0.0013,此行情由新浪财经计算得出,0,0,,2026-12-23";'
        )

    monkeypatch.setattr(east_money.transport, "_get_json", fail_json)
    monkeypatch.setattr(sina.quotes, "get_text", fake_text)
    result = asyncio.run(quote.get_hkd_cny_rate())
    assert result.ok is True
    assert result.source == "sina"
    assert result.date == date(2026, 12, 23)
    assert result.rate == pytest.approx(0.8554978570)
