"""Tonghuashun quote, consensus forecast and dividend fallback adapters."""

import asyncio
import json
from collections.abc import Iterator
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path
from typing import Any

import pytest

from golden_duckie.astock_data.models import DividendHistory, DividendRecord
from golden_duckie.astock_data.sources import ths
from golden_duckie.astock_data.stock import events
from golden_duckie.astock_data.storage.stock import events as event_storage
from golden_duckie.astock_data.storage.stock.models import StockDataset
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.parse import CN_TZ
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

SECID = SecID(MarketType.SH, "600941")


@pytest.fixture(autouse=True)
def _isolated_event_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path / "data"))
    reset_settings_cache()
    yield
    reset_settings_cache()


def test_ths_quote_parses_jsonp_and_unsupported_markets_return_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    items = {
        "5": "600941",
        "name": "中国移动",
        "10": "104.58",
        "6": "104.27",
        "7": "104.06",
        "8": "104.67",
        "9": "103.65",
        "199112": "0.30",
        "264648": "0.310",
        "2942": "16.033",
        "134152": "16.559",
        "3153": "17.744",
        "1968584": "0.576",
        "1149395": "1.625",
        "592920": "1.625",
        "3475914": "94411464000.000",
        "3541450": "2270193200000.000",
        "1771976": "1.170",
        "24": "104.56",
        "13": "5200918.00",
        "19": "541936940.00",
        "69": "114.70",
        "70": "93.84",
        "updateTime": "2026-12-25 11:30",
    }

    async def fake_get_text(
        url: str,
        referer: str | None = None,
        encoding: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        assert url == "https://d.10jqka.com.cn/v2/realhead/hs_600941/last.js"
        assert referer == ths.THS_QUOTE_REFERER
        assert encoding == "utf-8"
        assert headers is None
        return "quotebridge_v2_realhead_hs_600941_last(" + json.dumps({"items": items}) + ")"

    monkeypatch.setattr(ths.quotes, "get_text", fake_get_text)
    snapshot = asyncio.run(ths.fetch_quote(SECID))
    assert snapshot is not None
    assert snapshot.source == "ths"
    assert snapshot.symbol_code == "600941"
    assert snapshot.name == "中国移动"
    assert snapshot.price == pytest.approx(104.58)
    assert snapshot.prev_close == pytest.approx(104.27)
    assert snapshot.change == pytest.approx(0.31)
    assert snapshot.change_ratio == pytest.approx(3e-3)
    assert snapshot.open == pytest.approx(104.06)
    assert snapshot.high == pytest.approx(104.67)
    assert snapshot.low == pytest.approx(103.65)
    assert snapshot.limit_up == pytest.approx(114.70)
    assert snapshot.limit_down == pytest.approx(93.84)
    assert snapshot.avg_price == pytest.approx(104.56)
    assert snapshot.volume_lots == 52009
    assert snapshot.amount == pytest.approx(541936940.0)
    assert snapshot.turnover_rate == pytest.approx(5.8e-3)
    assert snapshot.amplitude == pytest.approx(9.8e-3)
    assert snapshot.volume_ratio == pytest.approx(1.17)
    assert snapshot.pe == pytest.approx(17.744)
    assert snapshot.pe_ttm == pytest.approx(17.744)
    assert snapshot.pb == pytest.approx(1.625)
    assert snapshot.total_market_cap == pytest.approx(2.2701932e12)
    assert snapshot.float_market_cap == pytest.approx(9.4411464e10)
    assert snapshot.as_of is not None
    assert snapshot.as_of.isoformat() == "2026-12-25T11:30:00"

    assert asyncio.run(ths.fetch_quote(SecID(MarketType.HK_STOCK, "00941"))) is None


def test_ths_quote_index_uses_zs_jsonp_path(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get_text(
        url: str,
        referer: str | None = None,
        encoding: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        assert url.endswith("/zs_1A0001/last.js")
        assert referer == ths.THS_QUOTE_REFERER
        assert encoding == "utf-8"
        assert headers is None
        return (
            "cb("
            + json.dumps(
                {
                    "items": {
                        "5": "1A0001",
                        "name": "上证指数",
                        "10": "3568.51",
                        "6": "3583.72",
                        "7": "3577.83",
                        "8": "3600.39",
                        "9": "3568.37",
                        "199112": "-0.42",
                        "264648": "-15.210",
                        "updateTime": "2026-12-25 11:30",
                    }
                }
            )
            + ")"
        )

    monkeypatch.setattr(ths.quotes, "get_text", fake_get_text)
    snapshot = asyncio.run(ths.fetch_quote(SecID(MarketType.SH, "000001")))
    assert snapshot is not None
    assert snapshot.name == "上证指数"
    assert snapshot.price == pytest.approx(3568.51)
    assert snapshot.change_ratio == pytest.approx(-4.2e-3)


def test_ths_consensus_forecast_parses_eps_and_net_profit_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = """
    <html><head><title>中国移动(600941) 盈利预测_F10_同花顺金融服务网</title></head>
    <body>
    <p>截至2026-12-20，6个月以内共有 <strong>13</strong> 家机构对中国移动的2026年度业绩作出预测</p>
    <table class="m_table">
      <caption>单位：元汇总--预测年报每股收益</caption>
      <thead><tr><th>年度</th><th>预测机构数</th><th>最小值</th><th>均值</th><th>最大值</th><th>行业平均数</th></tr></thead>
      <tbody>
        <tr><th>2027</th><td>13</td><td>6.00</td><td>6.22</td><td>6.67</td><td>2.79</td></tr>
        <tr><th>2026</th><td>13</td><td>5.81</td><td>6.04</td><td>6.35</td><td>2.71</td></tr>
      </tbody>
    </table>
    <table class="m_table">
      <caption>单位：亿元汇总--预测年报净利润</caption>
      <thead><tr><th>年度</th><th>预测机构数</th><th>最小值</th><th>均值</th><th>最大值</th><th>行业平均数</th></tr></thead>
      <tbody>
        <tr><th>2026</th><td>13</td><td>1260.00</td><td>1300.50</td><td>1350.00</td><td>100.00</td></tr>
        <tr><th>2027</th><td>13</td><td>1310.00</td><td>1350.25</td><td>1400.00</td><td>110.00</td></tr>
      </tbody>
    </table>
    </body></html>
    """

    async def fake_get_text(
        url: str,
        referer: str | None = None,
        encoding: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        assert url == "https://basic.10jqka.com.cn/600941/worth.html"
        assert referer == ths.THS_F10_REFERER
        assert encoding == "gbk"
        assert headers is None
        return html

    monkeypatch.setattr(ths.research, "get_text", fake_get_text)
    result = asyncio.run(ths.fetch_eps_forecast(SECID))
    assert result.ok is True
    assert result.source == "ths"
    assert result.name == "中国移动"
    assert result.as_of == Date(2026, 12, 20)
    assert result.num_lookback_months == 6
    assert result.num_forecasts == 2
    assert [item.year for item in result.forecasts] == [2026, 2027]
    latest = result.forecasts[0]
    assert latest.num_institutions == 13
    assert latest.eps_min == pytest.approx(5.81)
    assert latest.eps_mean == pytest.approx(6.04)
    assert latest.eps_max == pytest.approx(6.35)
    assert latest.eps_industry_avg == pytest.approx(2.71)
    assert latest.net_profit_min_cny == pytest.approx(1260.00 * 1e8)
    assert latest.net_profit_mean_cny == pytest.approx(1300.50 * 1e8)
    assert latest.net_profit_max_cny == pytest.approx(1350.00 * 1e8)
    assert latest.net_profit_industry_avg_cny == pytest.approx(100.00 * 1e8)


def test_ths_minute_kline_keeps_clock_time(monkeypatch: pytest.MonkeyPatch) -> None:
    stamp = int(DateTime(2026, 12, 23, 9, 35, tzinfo=CN_TZ).timestamp() * 1000)
    payload = {
        "status_code": 0,
        "data": {
            "quote_data": [
                {
                    "code": "600941",
                    "market": "17",
                    "data_fields": list(ths.THS_DATA_FIELDS),
                    "value": [[stamp, 104.0, 104.5, 103.9, 104.2, 100000, 10420000.0]],
                }
            ]
        },
    }

    async def fake_post(
        _url: str, _body: dict[str, object], headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        assert headers is not None
        return payload

    monkeypatch.setattr(ths.kline, "post_json", fake_post)
    result = asyncio.run(ths.fetch_kline(SECID, Period.MIN5, Adjust.NONE, 1, "中国移动"))
    row = result["bars"][0]
    assert isinstance(row.timestamp, DateTime)
    assert row.timestamp == DateTime.fromisoformat("2026-12-23T09:35:00")
    assert row.timestamp.tzinfo is None


def test_ths_dividends_parse_bonus_table(monkeypatch: pytest.MonkeyPatch) -> None:
    html = """
    <html><head><title>中国移动(600941) 分红融资_F10_同花顺金融服务网</title></head>
    <body>
    <table id="bonus_table">
      <thead><tr>
        <th>报告期</th><th>董事会日期</th><th>股东大会预案公告日期</th><th>实施公告日</th>
        <th>分红方案说明</th><th>A股股权登记日</th><th>A股除权除息日</th><th>AH分红总额</th>
        <th>方案进度</th><th>股利支付率</th><th>税前分红率</th>
      </tr></thead>
      <tbody>
        <tr>
          <td>2026中报</td><td>2026-08-14</td><td>--</td><td>2026-09-21</td>
          <td>10派25.10元(含税)</td><td>2026-09-29</td><td>2026-09-30</td>
          <td>544.44亿</td><td>实施方案</td><td>68.96%</td><td>--</td>
        </tr>
        <tr>
          <td>2025年报</td><td>2026-03-27</td><td>2026-05-22</td><td>2026-05-29</td>
          <td>10送2转3派22.012元(含税)</td><td>2026-06-04</td><td>2026-06-05</td>
          <td>477.21亿</td><td>实施方案</td><td>34.66%</td><td>2.2%</td>
        </tr>
      </tbody>
    </table>
    </body></html>
    """

    async def fake_get_text(
        url: str,
        referer: str | None = None,
        encoding: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        assert url == "https://basic.10jqka.com.cn/600941/bonus.html"
        assert referer == ths.THS_F10_REFERER
        assert encoding == "gbk"
        assert headers is None
        return html

    monkeypatch.setattr(ths.events, "get_text", fake_get_text)
    result = asyncio.run(ths.fetch_dividend_history(SECID, limit=1))
    assert result.ok is True
    assert result.name == "中国移动"
    assert result.num_records == 1
    assert result.has_more is True
    first = result.records[0]
    assert first.report_date == Date(2026, 6, 30)
    assert first.progress == "实施方案"
    assert first.plan == "10派25.10元(含税)"
    assert first.cash_dividend_per_10 == pytest.approx(25.10)
    assert first.bonus_per_10 is None
    assert first.transfer_per_10 is None
    assert first.dividend_yield is None
    assert first.notice_date == Date(2026, 9, 21)
    assert first.record_date == Date(2026, 9, 29)
    assert first.ex_dividend_date == Date(2026, 9, 30)

    all_rows = asyncio.run(ths.fetch_dividend_history(SECID, limit=10))
    second = all_rows.records[1]
    assert second.cash_dividend_per_10 == pytest.approx(22.012)
    assert second.bonus_per_10 == pytest.approx(2.0)
    assert second.transfer_per_10 == pytest.approx(3.0)
    assert second.dividend_yield == pytest.approx(2.2e-2)
    assert second.notice_date == Date(2026, 5, 29)
    assert all_rows.has_more is False


def test_stock_events_dividend_falls_back_to_ths_on_east_money_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_east_money(_secid: SecID, _kind: object, _limit: int) -> object:
        raise GoldenDuckieError("east_money down")

    expected_row = DividendRecord(
        report_date=Date(2025, 12, 31),
        progress="实施方案",
        plan="10派22.012元(含税)",
        cash_dividend_per_10=22.012,
        dividend_yield=2.2e-2,
        bonus_per_10=None,
        transfer_per_10=None,
        record_date=Date(2026, 6, 4),
        ex_dividend_date=Date(2026, 6, 5),
        notice_date=Date(2026, 5, 29),
        eps=None,
        bps=None,
        net_profit_yoy=None,
    )

    async def fake_ths_dividends(secid: SecID, limit: int) -> DividendHistory:
        assert secid == SECID
        assert limit == 5
        return DividendHistory(
            ok=True,
            secid=secid,
            name="中国移动",
            num_records=1,
            records=[expected_row],
            has_more=False,
        )

    monkeypatch.setattr(events.east_money, "fetch_stock_events", fail_east_money)
    monkeypatch.setattr(ths, "fetch_dividend_history", fake_ths_dividends)
    result = asyncio.run(events.get_events(SECID, limit=5))
    assert result.num_events == 1
    assert result.events == [expected_row]
    assert result.name == "中国移动"
    entries = event_storage.list_events(SECID)
    assert len(entries) == 1
    assert entries[0].dataset is StockDataset.DIVIDEND
    assert entries[0].source == "ths"
