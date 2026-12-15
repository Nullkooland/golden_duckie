"""Same-basis consensus aggregation and cross-validation tests."""

from datetime import date as Date
from datetime import datetime as DateTime

from golden_duckie.astock_analysis.consensus_validation import (
    _subtract_months,
    aggregate_forecasts,
    compare_forecasts,
)
from golden_duckie.astock_analysis.models import PriceAlignmentStatus
from golden_duckie.astock_analysis.presenters import consensus as consensus_presenter
from golden_duckie.astock_data.models import (
    ConsensusForecast,
    ConsensusForecastYear,
    FinancialSummaryRow,
    FiscalQuarter,
    ForecastYear,
    ResearchForecast,
    ResearchReportRecord,
)
from golden_duckie.core.types import MarketType, SecID

SECID = SecID(MarketType.SH, "600941")


def _report(
    org: str | None,
    date: Date | None,
    eps_2026: float | None = 6.0,
    eps_2027: float | None = 6.2,
    eps_2028: float | None = 6.4,
) -> ResearchReportRecord:
    return ResearchReportRecord(
        date=date,
        title=f"{org} report",
        org=org,
        rating="买入",
        previous_rating="买入",
        rating_change="维持",
        rating_change_code=3,
        researcher="研究员",
        industry="通信服务",
        forecast=ResearchForecast(
            this_year=ForecastYear(year=2026, eps=eps_2026, pe=15.0),
            next_year=ForecastYear(year=2027, eps=eps_2027, pe=14.0),
            year_after=ForecastYear(year=2028, eps=eps_2028, pe=13.0),
        ),
        pdf_url=None,
        report_info_code=f"{org}-{date}",
    )


def _summary_row(
    period_year: int,
    quarter: int,
    report_date: Date,
    notice_date: Date,
    eps: float,
) -> FinancialSummaryRow:
    return FinancialSummaryRow(
        period=FiscalQuarter(period_year, quarter),
        report_date=report_date,
        notice_date=notice_date,
        revenue=1000.0,
        revenue_text="1000亿",
        revenue_yoy=1e-2,
        revenue_qoq=None,
        net_profit=100.0,
        net_profit_text="100亿",
        net_profit_yoy=2e-2,
        net_profit_qoq=None,
        eps=eps,
        bps=50.0,
        roe=8e-2,
        gross_margin=0.30,
        operating_cashflow_per_share=1.0,
    )


def test_subtract_months_clamps_month_end() -> None:
    assert _subtract_months(Date(2026, 8, 31), 6) == Date(2026, 2, 28)
    assert _subtract_months(Date(2026, 12, 25), 6) == Date(2026, 6, 25)
    assert _subtract_months(Date(2026, 1, 15), 1) == Date(2025, 12, 15)


def test_aggregate_research_forecasts_aligns_window_and_dedupes() -> None:
    reports = [
        _report("A", Date(2026, 11, 1), 6.0, 6.2, 6.4),
        _report("A", Date(2026, 12, 1), 6.1, 6.3, 6.5),
        _report("B", Date(2026, 10, 1), 5.9, 6.1, 6.3),
        _report("C", Date(2026, 5, 1), 0.31, None, None),
        _report("D", Date(2026, 12, 26), 7.0, 7.2, 7.4),
        _report("E", None, 6.0, 6.1, 6.2),
    ]
    result = aggregate_forecasts(
        SECID,
        "中国移动",
        reports,
        as_of=Date(2026, 12, 25),
        num_lookback_months=6,
        has_more=True,
    )
    assert result.as_of == Date(2026, 12, 25)
    assert result.window_start == Date(2026, 6, 25)
    assert result.num_reports_all == 6
    assert result.num_reports_in_window == 3
    assert result.num_institutions_unique == 2
    assert result.num_reports_skipped_before_window == 1
    assert result.num_reports_skipped_after_as_of == 1
    assert result.num_reports_skipped_missing_date == 1
    assert result.earliest_report_date == Date(2026, 10, 1)
    assert result.latest_report_date == Date(2026, 12, 1)
    year_2026 = result.years[0]
    assert year_2026.year == 2026
    assert year_2026.num_institutions == 2
    assert year_2026.eps_mean == 6.0
    assert year_2026.eps_median == 6.0
    assert year_2026.eps_min == 5.9
    assert year_2026.eps_max == 6.1
    assert year_2026.latest_report_date == Date(2026, 12, 1)
    assert any("truncated" in warning for warning in result.warnings)
    assert "研报预测聚合" in consensus_presenter.render_research_forecast_aggregate(result)


def test_compare_consensus_forecasts_uses_point_in_time_local_financials() -> None:
    ths = ConsensusForecast(
        ok=True,
        secid=SECID,
        name="中国移动",
        source="ths",
        num_forecasts=3,
        forecasts=[
            ConsensusForecastYear(
                year=2026,
                num_institutions=13,
                eps_min=5.81,
                eps_mean=6.04,
                eps_max=6.35,
                eps_industry_avg=2.71,
                net_profit_min_cny=None,
                net_profit_mean_cny=None,
                net_profit_max_cny=None,
                net_profit_industry_avg_cny=None,
            ),
            ConsensusForecastYear(
                year=2027,
                num_institutions=13,
                eps_min=6.0,
                eps_mean=6.22,
                eps_max=6.67,
                eps_industry_avg=2.79,
                net_profit_min_cny=None,
                net_profit_mean_cny=None,
                net_profit_max_cny=None,
                net_profit_industry_avg_cny=None,
            ),
            ConsensusForecastYear(
                year=2028,
                num_institutions=12,
                eps_min=6.16,
                eps_mean=6.46,
                eps_max=6.79,
                eps_industry_avg=3.05,
                net_profit_min_cny=None,
                net_profit_mean_cny=None,
                net_profit_max_cny=None,
                net_profit_industry_avg_cny=None,
            ),
        ],
        as_of=Date(2026, 12, 25),
        num_lookback_months=6,
    )
    reports = [
        _report("A", Date(2026, 12, 1), 6.1, 6.3, 6.5),
        _report("B", Date(2026, 11, 1), 5.9, 6.1, 6.3),
    ]
    aggregate = aggregate_forecasts(
        SECID,
        "中国移动",
        reports,
        as_of=Date(2026, 12, 25),
        num_lookback_months=6,
    )
    summary_rows = [
        _summary_row(2025, 4, Date(2025, 12, 31), Date(2026, 3, 27), 6.35),
        _summary_row(2026, 3, Date(2026, 9, 30), Date(2026, 10, 22), 4.5),
        # Not yet published at the consensus cutoff: must be excluded.
        _summary_row(2026, 4, Date(2026, 12, 31), Date(2027, 3, 27), 6.10),
    ]
    result = compare_forecasts(
        SECID,
        "中国移动",
        ths,
        aggregate,
        price=100.0,
        price_as_of=DateTime.fromisoformat("2026-12-25T11:30:00"),
        summary_rows=summary_rows,
    )
    assert result.primary_as_of == Date(2026, 12, 25)
    assert result.effective_as_of == Date(2026, 12, 25)
    assert result.window_start == Date(2026, 6, 25)
    assert result.price_date_alignment is PriceAlignmentStatus.ALIGNED
    assert len(result.comparison) == 3
    first = result.comparison[0]
    assert first.year == 2026
    assert first.primary_eps_mean == 6.04
    assert first.secondary_eps_mean == 6.0
    assert first.mean_diff == -6.6e-3
    assert first.primary_forward_pe == 16.56
    assert first.secondary_forward_pe == 16.67
    assert result.latest_summary is not None
    assert result.latest_summary.report_date == Date(2026, 9, 30)
    assert result.latest_summary.eps == 4.5
    assert result.latest_annual is not None
    assert result.latest_annual.report_date == Date(2025, 12, 31)
    assert result.latest_annual.eps == 6.35
    assert any("thin_secondary_sample" in warning for warning in result.warnings)
    assert "同口径一致预期交叉验证" in consensus_presenter.render_forecast_comparison(result)
    assert "本地实际财务基线" in consensus_presenter.render_forecast_comparison(result)


def test_compare_consensus_flags_price_date_mismatch() -> None:
    ths = ConsensusForecast(
        ok=True,
        secid=SECID,
        name="中国移动",
        source="ths",
        num_forecasts=1,
        forecasts=[
            ConsensusForecastYear(
                year=2026,
                num_institutions=13,
                eps_min=5.81,
                eps_mean=6.04,
                eps_max=6.35,
                eps_industry_avg=2.71,
                net_profit_min_cny=None,
                net_profit_mean_cny=None,
                net_profit_max_cny=None,
                net_profit_industry_avg_cny=None,
            )
        ],
        as_of=Date(2026, 12, 25),
        num_lookback_months=6,
    )
    aggregate = aggregate_forecasts(
        SECID,
        "中国移动",
        [_report("A", Date(2026, 12, 1), 6.1, None, None)],
        as_of=Date(2026, 12, 25),
        num_lookback_months=6,
    )
    result = compare_forecasts(
        SECID,
        "中国移动",
        ths,
        aggregate,
        price=100.0,
        price_as_of=DateTime.fromisoformat("2026-12-24T15:00:00"),
        summary_rows=[],
    )
    assert result.price_date_alignment is PriceAlignmentStatus.MISALIGNED
    assert any("price_date_mismatch" in warning for warning in result.warnings)
    assert any("no_local_financial_summary_as_of" in warning for warning in result.warnings)
