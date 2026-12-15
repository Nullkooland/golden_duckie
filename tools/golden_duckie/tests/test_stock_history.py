"""Stock-history aggregation: events and research reports use per-stock storage."""

import asyncio
from collections.abc import Iterator
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import pytest

from golden_duckie.astock_data.models import (
    DividendRecord,
    ForecastYear,
    ResearchForecast,
    ResearchReport,
    ResearchReportRecord,
    StockEventKind,
    StockEvents,
)
from golden_duckie.astock_data.stock import events, research_reports
from golden_duckie.astock_data.storage import stock as stock_storage
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.parse import CN_TZ
from golden_duckie.core.types import MarketType, SecID

SECID = SecID(MarketType.SH, "600941")
NOW = DateTime(2026, 12, 23, 12, tzinfo=CN_TZ)


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def _dividend() -> DividendRecord:
    return DividendRecord(
        report_date=Date(2025, 12, 31),
        progress="实施",
        plan="10派2.4",
        cash_dividend_per_10=2.4,
        dividend_yield=2.3e-2,
        bonus_per_10=None,
        transfer_per_10=None,
        record_date=Date(2026, 1, 9),
        ex_dividend_date=Date(2026, 1, 12),
        notice_date=Date(2026, 1, 5),
        eps=6.0,
        bps=64.0,
        net_profit_yoy=2.5e-2,
    )


def _research() -> ResearchReportRecord:
    return ResearchReportRecord(
        date=Date(2026, 11, 20),
        title="三季报点评",
        org="测试证券",
        rating="买入",
        previous_rating="增持",
        rating_change="上调",
        rating_change_code=1,
        researcher="张三",
        industry="通信",
        forecast=ResearchForecast(
            this_year=ForecastYear(year=2026, eps=6.4, pe=16.0),
            next_year=ForecastYear(year=2027, eps=6.7, pe=15.0),
            year_after=ForecastYear(year=2028, eps=7.0, pe=14.0),
        ),
        pdf_url="https://example.com/r1.pdf",
        report_info_code="R1",
    )


def test_stock_events_aggregation_caches_dividend(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def fake_events(secid: SecID, kind: StockEventKind, limit: int) -> StockEvents:
        nonlocal calls
        assert secid == SECID
        assert kind is StockEventKind.DIVIDEND
        assert limit == 1
        calls += 1
        return StockEvents(
            ok=True,
            secid=secid,
            name="测试移动",
            kind=kind,
            num_events=1,
            events=[_dividend()],
            has_more=False,
        )

    monkeypatch.setattr(events.east_money, "fetch_stock_events", fake_events)
    first = asyncio.run(events.get_events(SECID, StockEventKind.DIVIDEND, 1))
    second = asyncio.run(events.get_events(SECID, StockEventKind.DIVIDEND, 1))
    assert calls == 1
    assert first.name == "测试移动"
    assert second.name == "测试移动"
    assert len(second.events) == 1
    entries = stock_storage.list_data(SECID)
    dividend_entry = next(entry for entry in entries if entry.dataset.value == "dividend")
    assert dividend_entry.source == "east_money"
    assert dividend_entry.num_rows == 1


def test_research_reports_aggregation_caches_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def fake_reports(secid: SecID, limit: int, days: int) -> ResearchReport:
        nonlocal calls
        assert secid == SECID
        assert limit == 1
        assert days == 0
        calls += 1
        return ResearchReport(
            ok=True,
            secid=secid,
            name="测试移动",
            num_days=None,
            num_reports_all=1,
            num_reports=1,
            reports=[_research()],
            has_more=False,
        )

    monkeypatch.setattr(research_reports.east_money, "fetch_research_reports", fake_reports)
    first = asyncio.run(research_reports.get_reports(SECID, 1, 0))
    second = asyncio.run(research_reports.get_reports(SECID, 1, 0))
    assert calls == 1
    assert first.reports[0].report_info_code == "R1"
    assert second.reports[0].report_info_code == "R1"
    entries = stock_storage.list_data(SECID)
    report_entry = next(entry for entry in entries if entry.dataset.value == "research_reports")
    assert report_entry.name == "测试移动"
    assert report_entry.start_date == Date(2026, 11, 20)


def test_dividend_is_not_stored_in_financial_storage_layer() -> None:
    assert not hasattr(stock_storage.financials, "store_dividend")
    assert not hasattr(events, "get_dividend_history")
