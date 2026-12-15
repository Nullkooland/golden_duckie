"""Storage management APIs: list_* / load_* / store_* and range overwrite."""

from collections.abc import Iterator
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl
import pytest

from golden_duckie.astock_data.models import (
    DividendRecord,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
    ForecastYear,
    ResearchForecast,
    ResearchReportRecord,
    RestrictedReleaseRecord,
    ShareholderCountRecord,
    TreasuryYield,
    TreasuryYieldPoint,
)
from golden_duckie.astock_data.storage import stock as stock_storage
from golden_duckie.astock_data.storage import treasury as treasury_storage
from golden_duckie.astock_data.storage.stock import financials as financial_storage
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.types import MarketType, SecID

SECID = SecID(MarketType.SH, "600941")


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def _summary(
    year: int,
    *,
    net_profit: float,
    notice_day: Date,
) -> FinancialSummaryRow:
    return FinancialSummaryRow(
        period=FiscalQuarter(year, 4),
        report_date=Date(year, 12, 31),
        notice_date=notice_day,
        revenue=net_profit * 10,
        revenue_text="",
        revenue_yoy=None,
        revenue_qoq=None,
        net_profit=net_profit,
        net_profit_text="",
        net_profit_yoy=None,
        net_profit_qoq=None,
        eps=1.0,
        bps=10.0,
        roe=0.10,
        gross_margin=0.30,
        operating_cashflow_per_share=1.0,
    )


def _report(
    rows: list[FinancialSummaryRow], *, retrieved: DateTime | None = None
) -> FinancialReport:
    return FinancialReport(
        ok=True,
        secid=SECID,
        name="测试移动",
        industry=None,
        unit="CNY",
        num_rows=len(rows),
        summary=rows,
        income=[],
        balance=[],
        cashflow=[],
        source="east_money",
    )


def test_financial_storage_list_load_range_and_overwrite() -> None:
    first = _report(
        [
            _summary(2025, net_profit=200.0, notice_day=Date(2026, 3, 20)),
            _summary(2024, net_profit=100.0, notice_day=Date(2025, 3, 20)),
        ]
    )
    entry = financial_storage.store_snapshot(
        SECID, stock_storage.StockDataset.FINANCIAL_REPORT, first
    )
    assert entry.identifier == f"{SECID}:financial_report"
    entries = financial_storage.list_snapshots()
    assert len(entries) == 1
    assert entries[0].secid == SECID
    assert entries[0].source == "east_money"
    assert entries[0].updated_at.tzinfo is None

    second = _report(
        [
            _summary(2026, net_profit=300.0, notice_day=Date(2027, 3, 20)),
            _summary(2025, net_profit=222.0, notice_day=Date(2026, 3, 25)),
        ],
        retrieved=DateTime.fromisoformat("2026-12-24T09:00:00"),
    )
    financial_storage.store_snapshot(SECID, stock_storage.StockDataset.FINANCIAL_REPORT, second)
    merged = financial_storage.load_snapshot(
        SECID, stock_storage.StockDataset.FINANCIAL_REPORT, FinancialReport
    )
    assert merged is not None
    summary = merged.result.summary
    assert [row.net_profit for row in summary] == [300.0, 222.0, 100.0]

    ranged = financial_storage.load_snapshot(
        SECID,
        stock_storage.StockDataset.FINANCIAL_REPORT,
        FinancialReport,
        start_date=Date(2026, 6, 1),
        end_date=Date(2026, 12, 31),
    )
    assert ranged is not None
    assert [row.net_profit for row in ranged.result.summary] == [300.0]

    replacement = _report([_summary(2025, net_profit=250.0, notice_day=Date(2026, 3, 28))])
    financial_storage.store_snapshot(
        SECID,
        stock_storage.StockDataset.FINANCIAL_REPORT,
        replacement,
        start_date=Date(2025, 1, 1),
        end_date=Date(2025, 12, 31),
        overwrite=True,
    )
    final = financial_storage.load_snapshot(
        SECID, stock_storage.StockDataset.FINANCIAL_REPORT, FinancialReport
    )
    assert final is not None
    assert [row.net_profit for row in final.result.summary] == [300.0, 250.0, 100.0]


def test_treasury_storage_curve_and_history_range_management(data_dir: Path) -> None:
    curve = TreasuryYield(
        ok=True,
        source="east_money",
        date=Date(2026, 12, 23),
        y2=1.4e-2,
        y5=1.7e-2,
        y10=1.8e-2,
        y30=2.1e-2,
        spread_10y_2y=4e-3,
    )
    treasury_storage.store_curve(curve)
    curves = treasury_storage.load_curve()
    assert len(curves) == 1
    assert curves[0].y10 == 1.8e-2
    curve_schema = pl.scan_parquet(data_dir / "treasury" / "yield_curve.parquet").collect_schema()
    assert isinstance(curve_schema["source"], pl.Categorical)
    assert curve_schema.names() == [
        "date",
        "source",
        "y2",
        "y5",
        "y10",
        "y30",
        "spread_10y_2y",
    ]

    points = [
        TreasuryYieldPoint(Date(2026, 12, 1), 1.7e-2),
        TreasuryYieldPoint(Date(2026, 12, 2), 1.75e-2),
        TreasuryYieldPoint(Date(2026, 12, 3), 1.8e-2),
    ]
    treasury_storage.store_history("east_money", points)
    stored = treasury_storage.load_history("east_money")
    assert [point.y10 for point in stored] == [1.7e-2, 1.75e-2, 1.8e-2]
    ranged = treasury_storage.load_history(
        "east_money", start_date=Date(2026, 12, 2), end_date=Date(2026, 12, 2)
    )
    assert [point.y10 for point in ranged] == [1.75e-2]

    treasury_storage.store_history("east_money", [TreasuryYieldPoint(Date(2026, 12, 2), 1.9e-2)])
    updated = treasury_storage.load_history("east_money")
    assert [point.y10 for point in updated] == [1.7e-2, 1.9e-2, 1.8e-2]

    treasury_storage.store_history(
        "east_money",
        [TreasuryYieldPoint(Date(2026, 12, 2), 2e-2)],
        overwrite=True,
    )
    replaced = treasury_storage.load_history("east_money")
    assert [point.y10 for point in replaced] == [2e-2]
    entries = treasury_storage.list_datasets()
    identifiers = {entry.identifier for entry in entries}
    assert identifiers == {"yield_curve", "yield_history:east_money"}
    history_entry = next(
        entry for entry in entries if entry.identifier == "yield_history:east_money"
    )
    assert history_entry.num_rows == 1
    assert history_entry.updated_at.tzinfo is None


def test_treasury_storage_overwrite_date_range_only() -> None:
    points = [
        TreasuryYieldPoint(Date(2026, 12, 1), 1.7e-2),
        TreasuryYieldPoint(Date(2026, 12, 2), 1.75e-2),
        TreasuryYieldPoint(Date(2026, 12, 3), 1.8e-2),
    ]
    treasury_storage.store_history("china_bond", points)
    treasury_storage.store_history(
        "china_bond",
        [TreasuryYieldPoint(Date(2026, 12, 2), 1.95e-2)],
        start_date=Date(2026, 12, 2),
        end_date=Date(2026, 12, 2),
        overwrite=True,
    )
    stored = treasury_storage.load_history("china_bond")
    assert [point.y10 for point in stored] == [1.7e-2, 1.95e-2, 1.8e-2]


def test_treasury_storage_handles_missing_date_without_fake_row() -> None:
    curve = TreasuryYield(
        ok=True,
        source="east_money",
        date=None,
        y2=None,
        y5=None,
        y10=1.8e-2,
        y30=None,
        spread_10y_2y=None,
    )
    entry = treasury_storage.store_curve(curve)
    assert entry.num_rows == 0
    assert treasury_storage.load_curve() == []


def _dividend(report_day: Date, cash: float, progress: str = "实施") -> DividendRecord:
    return DividendRecord(
        report_date=report_day,
        progress=progress,
        plan=f"10派{cash:g}",
        cash_dividend_per_10=cash,
        dividend_yield=2e-2,
        bonus_per_10=None,
        transfer_per_10=None,
        record_date=None,
        ex_dividend_date=Date(report_day.year + 1, 1, 10),
        notice_date=Date(report_day.year, 12, 20),
        eps=1.0,
        bps=10.0,
        net_profit_yoy=5e-2,
    )


def _holder(end_day: Date, count: int) -> ShareholderCountRecord:
    return ShareholderCountRecord(
        end_date=end_day,
        prev_end_date=Date(end_day.year, 1, 1),
        num_shareholders=count,
        num_shareholders_prev=count + 100,
        num_shareholders_changed=-100,
        holder_change_ratio=-2e-2,
        price_change_ratio=3e-2,
        avg_market_cap=100_000.0,
        avg_market_cap_text="10.00万",
        avg_hold_shares=1000.0,
        total_market_cap=1_000_000_000.0,
        total_market_cap_text="10.00亿",
        total_a_shares=1_000_000_000,
        notice_date=Date(end_day.year, 2, 1),
        share_change_reason="定期报告",
    )


def _unlock(free_day: Date) -> RestrictedReleaseRecord:
    return RestrictedReleaseRecord(
        free_date=free_day,
        free_shares=1_000_000,
        free_shares_text="100.00万",
        lift_market_cap=50_000_000.0,
        lift_market_cap_text="5000.00万",
        share_type="定向增发机构配售股份",
        num_shareholders=5,
        float_ratio=1.2e-2,
        total_ratio=8e-3,
        return_before_20d=-3e-2,
        return_after_20d=4e-2,
    )


def _research_report(
    publish_day: Date,
    code: str,
    *,
    eps: float = 6.5,
    title: str = "测试研报",
) -> ResearchReportRecord:
    years = (publish_day.year - 1, publish_day.year, publish_day.year + 1)
    return ResearchReportRecord(
        date=publish_day,
        title=title,
        org="测试证券",
        rating="买入",
        previous_rating="增持",
        rating_change="上调",
        rating_change_code=1,
        researcher="张三",
        industry="通信",
        forecast=ResearchForecast(
            this_year=ForecastYear(year=years[0], eps=eps, pe=15.0),
            next_year=ForecastYear(year=years[1], eps=eps + 0.5, pe=14.0),
            year_after=ForecastYear(year=years[2], eps=eps + 1.0, pe=13.0),
        ),
        pdf_url=f"https://example.com/{code}.pdf",
        report_info_code=code,
    )


def test_stock_event_storage_and_unified_index(data_dir: Path) -> None:
    first = stock_storage.events.store_events(
        SECID,
        stock_storage.StockDataset.DIVIDEND,
        [_dividend(Date(2025, 12, 31), 2.0), _dividend(Date(2024, 12, 31), 1.8)],
        name="测试移动",
        source="east_money",
    )
    assert first.dataset == stock_storage.StockDataset.DIVIDEND
    assert first.num_rows == 2
    loaded = [
        row
        for row in stock_storage.events.load_events(SECID, stock_storage.StockDataset.DIVIDEND)
        if isinstance(row, DividendRecord)
    ]
    assert [row.cash_dividend_per_10 for row in loaded] == [2.0, 1.8]
    assert loaded[0].ex_dividend_date == Date(2026, 1, 10)
    dividend_schema = pl.scan_parquet(
        data_dir / "stock" / str(SECID) / "events" / "dividend.parquet"
    ).collect_schema()
    assert isinstance(dividend_schema["progress"], pl.Categorical)

    stock_storage.events.store_events(
        SECID,
        stock_storage.StockDataset.DIVIDEND,
        [_dividend(Date(2024, 12, 31), 1.9)],
    )
    updated = [
        row
        for row in stock_storage.events.load_events(
            SECID,
            stock_storage.StockDataset.DIVIDEND,
            start_date=Date(2024, 1, 1),
            end_date=Date(2024, 12, 31),
        )
        if isinstance(row, DividendRecord)
    ]
    assert len(updated) == 1
    assert updated[0].cash_dividend_per_10 == 1.9

    stock_storage.events.store_events(
        SECID, stock_storage.StockDataset.NUM_SHAREHOLDERS, [_holder(Date(2026, 9, 30), 1000)]
    )
    stock_storage.events.store_events(
        SECID, stock_storage.StockDataset.RESTRICTED_RELEASE, [_unlock(Date(2027, 1, 5))]
    )
    stock_storage.events.store_events(
        SECID,
        stock_storage.StockDataset.DIVIDEND,
        [_dividend(Date(2025, 12, 31), 2.5)],
        start_date=Date(2025, 1, 1),
        end_date=Date(2025, 12, 31),
        overwrite=True,
    )
    dividends = [
        row
        for row in stock_storage.events.load_events(SECID, stock_storage.StockDataset.DIVIDEND)
        if isinstance(row, DividendRecord)
    ]
    assert [row.cash_dividend_per_10 for row in dividends] == [2.5, 1.9]

    financial_storage.store_snapshot(
        SECID,
        stock_storage.StockDataset.FINANCIAL_REPORT,
        _report([_summary(2025, net_profit=200.0, notice_day=Date(2026, 3, 20))]),
    )
    research_storage = stock_storage.research_reports
    research_storage.store_reports(
        SECID,
        [_research_report(Date(2026, 3, 20), "R1"), _research_report(Date(2025, 3, 20), "R2")],
        name="测试移动",
        source="east_money",
        num_reports_all=2,
    )
    report_schema = pl.scan_parquet(
        data_dir / "stock" / str(SECID) / "research_reports.parquet"
    ).collect_schema()
    assert isinstance(report_schema["rating"], pl.Categorical)
    entries = stock_storage.list_data(SECID)
    datasets = {entry.dataset.value for entry in entries}
    assert datasets == {
        "financial_report",
        "dividend",
        "num_shareholders",
        "restricted_release",
        "research_reports",
    }
    assert all(entry.updated_at.tzinfo is None for entry in entries)


def test_research_report_storage_upsert_range_and_flattening() -> None:
    research_storage = stock_storage.research_reports
    research_storage.store_reports(SECID, [_research_report(Date(2026, 3, 20), "R1", eps=6.5)])
    research_storage.store_reports(
        SECID,
        [
            _research_report(Date(2026, 3, 20), "R1", eps=6.8),
            _research_report(Date(2026, 6, 20), "R2"),
        ],
        name="测试移动",
        source="east_money",
    )
    latest = research_storage.load_reports(SECID)
    assert [row.report_info_code for row in latest] == ["R2", "R1"]
    assert latest[1].forecast.this_year.eps == 6.8
    assert latest[1].forecast.next_year.year == 2026

    ranged = research_storage.load_reports(
        SECID, start_date=Date(2026, 4, 1), end_date=Date(2026, 12, 31)
    )
    assert [row.report_info_code for row in ranged] == ["R2"]

    research_storage.store_reports(
        SECID,
        [_research_report(Date(2026, 6, 20), "R3", eps=7.0)],
        start_date=Date(2026, 6, 1),
        end_date=Date(2026, 6, 30),
        overwrite=True,
    )
    after = research_storage.load_reports(SECID)
    assert [row.report_info_code for row in after] == ["R3", "R1"]
    entry = research_storage.list_reports(SECID)[0]
    assert entry.source == "east_money"
    assert entry.name == "测试移动"
    assert entry.num_rows == 2
