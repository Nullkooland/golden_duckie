"""Same-basis cross-validation of consensus forecasts and local analysis.

The comparison aligns three clocks before doing any arithmetic:

* the primary consensus series has an explicit ``as_of`` date and lookback
  window (normally 6 months);
* the secondary research-report forecasts are filtered to that same
  ``[window_start, as_of]`` window and deduplicated to the latest report per
  institution and fiscal year;
* local financial reports are chosen point-in-time (notice date must not be
  after ``as_of``).

All numbers are extracted/aggregated from raw rows; this module does not fetch
anything and never mutates source data.
"""

import calendar
from collections.abc import Sequence
from datetime import date as Date
from datetime import datetime as DateTime

import polars as pl

from golden_duckie.astock_analysis.models import (
    ConsensusComparisonYear,
    ExplicitGrowthBasis,
    ExplicitGrowthMethod,
    ForecastComparison,
    LocalFinancialBaseline,
    PriceAlignmentStatus,
    ResearchForecastAggregate,
    ResearchForecastYearAggregate,
)
from golden_duckie.astock_data.models import (
    ConsensusCoverageStatus,
    ConsensusForecast,
    FinancialSummaryRow,
    ResearchReportRecord,
)
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.types import SecID

_MAX_LOOKBACK_MONTHS: int = 120
DEFAULT_LOOKBACK_MONTHS: int = 6
_THIN_SAMPLE_THRESHOLD: int = 3
_DIVERGENCE_THRESHOLD: float = 0.10
_EXPLICIT_GROWTH_MIN_INSTITUTIONS: int = 5
_EXPLICIT_GROWTH_FACTOR: float = 0.6
_EXPLICIT_GROWTH_CAP: float = 0.15


def _subtract_months(value: Date, months: int) -> Date:
    """Return ``value - months`` calendar months, clamping the day to month end."""
    total = value.year * 12 + (value.month - 1) - months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return Date(year, month, day)


def _latest_org_key(report: ResearchReportRecord, index: int) -> str:
    if report.org is not None and report.org != "":
        return report.org
    if report.report_info_code is not None and report.report_info_code != "":
        return report.report_info_code
    if report.title is not None and report.title != "":
        return report.title
    return f"unknown_{index}"


def _aggregate_year_rows(rows: list[dict[str, object]]) -> list[ResearchForecastYearAggregate]:
    if not rows:
        return []
    frame = pl.DataFrame(rows).with_columns(pl.col("date").cast(pl.Date))
    deduped = frame.sort(["org", "year", "date"]).unique(subset=["org", "year"], keep="last")
    aggregated = (
        deduped.group_by("year")
        .agg(
            pl.len().alias("num_institutions"),
            pl.col("eps").mean().round(4).alias("eps_mean"),
            pl.col("eps").median().round(4).alias("eps_median"),
            pl.col("eps").min().round(4).alias("eps_min"),
            pl.col("eps").max().round(4).alias("eps_max"),
            pl.col("date").max().alias("latest_report_date"),
        )
        .sort("year")
    )
    result: list[ResearchForecastYearAggregate] = []
    for row in aggregated.iter_rows(named=True):
        result.append(
            ResearchForecastYearAggregate(
                year=int(row["year"]),
                num_institutions=int(row["num_institutions"]),
                eps_mean=float(row["eps_mean"]) if row["eps_mean"] is not None else None,
                eps_median=float(row["eps_median"]) if row["eps_median"] is not None else None,
                eps_min=float(row["eps_min"]) if row["eps_min"] is not None else None,
                eps_max=float(row["eps_max"]) if row["eps_max"] is not None else None,
                latest_report_date=row["latest_report_date"],
            )
        )
    return result


def aggregate_forecasts(
    secid: SecID,
    name: str | None,
    reports: Sequence[ResearchReportRecord],
    *,
    as_of: Date,
    num_lookback_months: int = DEFAULT_LOOKBACK_MONTHS,
    has_more: bool = False,
) -> ResearchForecastAggregate:
    """Filter and aggregate secondary report forecasts on a fixed time window.

    Only reports dated in ``[as_of - num_lookback_months, as_of]`` are included.
    For each institution and fiscal year, the latest report wins; institution
    and fiscal-year keys are taken from the report as already mapped by the
    source adapter.
    """
    if num_lookback_months < 1 or num_lookback_months > _MAX_LOOKBACK_MONTHS:
        raise InvalidInputError(f"num_lookback_months must be within 1..{_MAX_LOOKBACK_MONTHS}")
    window_start = _subtract_months(as_of, num_lookback_months)
    in_window_dates: list[Date] = []
    in_window_orgs: set[str] = set()
    num_reports_in_window = 0
    skipped_before = 0
    skipped_after = 0
    num_reports_skipped_missing_date = 0
    forecast_rows: list[dict[str, object]] = []

    for index, report in enumerate(reports):
        if report.date is None:
            num_reports_skipped_missing_date += 1
            continue
        if report.date < window_start:
            skipped_before += 1
            continue
        if report.date > as_of:
            skipped_after += 1
            continue
        num_reports_in_window += 1
        in_window_dates.append(report.date)
        org = _latest_org_key(report, index)
        in_window_orgs.add(org)
        for forecast in (
            report.forecast.this_year,
            report.forecast.next_year,
            report.forecast.year_after,
        ):
            if forecast.eps is None:
                continue
            forecast_rows.append(
                {
                    "org": org,
                    "year": forecast.year,
                    "date": report.date,
                    "eps": forecast.eps,
                }
            )

    years = _aggregate_year_rows(forecast_rows)
    warnings: list[str] = []
    if has_more:
        warnings.append("research_reports_truncated_at_limit; oldest reports may be omitted")
    if num_reports_skipped_missing_date:
        warnings.append(f"research_reports_missing_date:{num_reports_skipped_missing_date}")
    if num_reports_in_window == 0:
        warnings.append("no_research_reports_in_window")
    if num_reports_in_window > 0 and not years:
        warnings.append("no_valid_eps_forecasts_in_window")
    non_positive = sum(
        1 for row in forecast_rows if isinstance(row["eps"], float) and row["eps"] <= 0
    )
    if non_positive:
        warnings.append(f"non_positive_eps_forecasts:{non_positive}")

    return ResearchForecastAggregate(
        ok=True,
        secid=secid,
        name=name,
        as_of=as_of,
        num_lookback_months=num_lookback_months,
        window_start=window_start,
        num_reports_all=len(reports),
        num_reports_in_window=num_reports_in_window,
        num_institutions_unique=len(in_window_orgs),
        num_reports_skipped_before_window=skipped_before,
        num_reports_skipped_after_as_of=skipped_after,
        num_reports_skipped_missing_date=num_reports_skipped_missing_date,
        earliest_report_date=min(in_window_dates) if in_window_dates else None,
        latest_report_date=max(in_window_dates) if in_window_dates else None,
        years=years,
        warnings=warnings,
    )


def _point_in_time_eligible(row: FinancialSummaryRow, as_of: Date) -> bool:
    if row.report_date is None:
        return False
    if row.report_date > as_of:
        return False
    notices = row.notice_date
    return notices is None or notices <= as_of


def _summary_sort_key(row: FinancialSummaryRow) -> tuple[int, int, Date]:
    period = row.period
    if period is not None:
        return (period.year, period.quarter, row.report_date or Date.min)
    return (0, 0, row.report_date or Date.min)


def _baseline_from_summary(row: FinancialSummaryRow | None) -> LocalFinancialBaseline | None:
    if row is None:
        return None
    return LocalFinancialBaseline(
        period=row.period,
        report_date=row.report_date,
        notice_date=row.notice_date,
        eps=row.eps,
        revenue=row.revenue,
        net_profit=row.net_profit,
        revenue_yoy=row.revenue_yoy,
        net_profit_yoy=row.net_profit_yoy,
        roe=row.roe,
        bps=row.bps,
    )


def _select_local_financials(
    summary_rows: Sequence[FinancialSummaryRow], as_of: Date
) -> tuple[LocalFinancialBaseline | None, LocalFinancialBaseline | None]:
    eligible = [row for row in summary_rows if _point_in_time_eligible(row, as_of)]
    latest = max(eligible, key=_summary_sort_key) if eligible else None
    annual = [row for row in eligible if row.period is not None and row.period.quarter == 4]
    latest_annual = max(annual, key=_summary_sort_key) if annual else None
    return _baseline_from_summary(latest), _baseline_from_summary(latest_annual)


def _relative_diff(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return round(numerator / denominator - 1, 4)


def _forward_pe(price: float | None, eps: float | None) -> float | None:
    if price is None or eps is None or price <= 0 or eps <= 0:
        return None
    return round(price / eps, 2)


def _cagr(start: float, end: float, years: int) -> float | None:
    if years <= 0 or start <= 0 or end <= 0:
        return None
    return round((end / start) ** (1 / years) - 1, 4)


def _consensus_two_year_cagr(
    forecasts: Sequence[tuple[int, float | None, int | None]],
) -> tuple[float | None, tuple[int, ...], int | None]:
    """Pick the first two forecast years two years apart and compute EPS CAGR."""
    points = [
        (year, eps, num_institutions)
        for year, eps, num_institutions in forecasts
        if eps is not None and eps > 0
    ]
    by_year = {year: (eps, num_institutions) for year, eps, num_institutions in points}
    for start_year, start_eps, num_institutions_start in points:
        end = by_year.get(start_year + 2)
        if end is None:
            continue
        end_eps, num_institutions_end = end
        growth = _cagr(start_eps, end_eps, 2)
        if growth is None:
            continue
        institution_values = [
            value for value in (num_institutions_start, num_institutions_end) if value is not None
        ]
        num_institutions = min(institution_values) if institution_values else None
        return growth, (start_year, start_year + 2), num_institutions
    return None, (), None


def _historical_five_year_cagr(
    summary_rows: Sequence[FinancialSummaryRow], as_of: Date
) -> tuple[float | None, tuple[int, ...]]:
    annual: dict[int, float] = {}
    for row in summary_rows:
        if not _point_in_time_eligible(row, as_of):
            continue
        period = row.period
        if period is None or period.quarter != 4:
            continue
        if row.eps is not None and row.eps > 0 and period.year not in annual:
            annual[period.year] = row.eps
    years = sorted(annual)
    if len(years) < 2:
        return None, ()
    latest = years[-1]
    base_candidates = [year for year in years if latest - year >= 5]
    base = max(base_candidates) if base_candidates else min(years)
    if base >= latest:
        return None, ()
    growth = _cagr(annual[base], annual[latest], latest - base)
    return growth, (base, latest)


def derive_explicit_growth(
    primary: ConsensusForecast,
    secondary: ResearchForecastAggregate,
    summary_rows: Sequence[FinancialSummaryRow],
    as_of: Date,
) -> ExplicitGrowthBasis:
    """Apply the documented explicit_growth rule and report its basis.

    Rule: consensus 2-year EPS CAGR x 0.6, capped at 15%. Prefer the primary
    consensus when it has at least 5 institutions; otherwise the secondary
    research-report consensus with at least 5 institutions; otherwise fall back
    to the 5-year historical annual EPS CAGR x 0.6.
    """
    primary_points = [
        (item.year, item.eps_mean, item.num_institutions) for item in primary.forecasts
    ]
    coverage = primary.coverage_status
    if coverage is ConsensusCoverageStatus.COVERED:
        growth, years, num_institutions = _consensus_two_year_cagr(primary_points)
        if (
            growth is not None
            and num_institutions is not None
            and num_institutions >= _EXPLICIT_GROWTH_MIN_INSTITUTIONS
        ):
            raw_capped = min(growth * _EXPLICIT_GROWTH_FACTOR, _EXPLICIT_GROWTH_CAP)
            return ExplicitGrowthBasis(
                value=round(raw_capped, 4),
                raw_growth=growth,
                cap=_EXPLICIT_GROWTH_CAP,
                factor=_EXPLICIT_GROWTH_FACTOR,
                method=ExplicitGrowthMethod.PRIMARY_CONSENSUS,
                num_institutions=num_institutions,
                min_num_institutions=_EXPLICIT_GROWTH_MIN_INSTITUTIONS,
                basis_years=years,
                note="主一致预期两年 EPS CAGR×0.6，cap 15%。",
            )
    secondary_points = [
        (item.year, item.eps_median, item.num_institutions) for item in secondary.years
    ]
    secondary_growth, secondary_years, num_institutions_secondary = _consensus_two_year_cagr(
        secondary_points
    )
    if (
        secondary_growth is not None
        and num_institutions_secondary is not None
        and num_institutions_secondary >= _EXPLICIT_GROWTH_MIN_INSTITUTIONS
    ):
        capped = min(secondary_growth * _EXPLICIT_GROWTH_FACTOR, _EXPLICIT_GROWTH_CAP)
        return ExplicitGrowthBasis(
            value=round(capped, 4),
            raw_growth=secondary_growth,
            cap=_EXPLICIT_GROWTH_CAP,
            factor=_EXPLICIT_GROWTH_FACTOR,
            method=ExplicitGrowthMethod.SECONDARY_CONSENSUS,
            num_institutions=num_institutions_secondary,
            min_num_institutions=_EXPLICIT_GROWTH_MIN_INSTITUTIONS,
            basis_years=secondary_years,
            note=(
                "主一致预期缺失或机构数不足 5 家，改用次源近窗口研报中位数两年 EPS "
                "CAGR×0.6，cap 15%。"
            ),
        )
    hist_growth, hist_years = _historical_five_year_cagr(summary_rows, as_of)
    if hist_growth is not None:
        capped = min(hist_growth * _EXPLICIT_GROWTH_FACTOR, _EXPLICIT_GROWTH_CAP)
        return ExplicitGrowthBasis(
            value=round(capped, 4),
            raw_growth=hist_growth,
            cap=_EXPLICIT_GROWTH_CAP,
            factor=_EXPLICIT_GROWTH_FACTOR,
            method=ExplicitGrowthMethod.HISTORICAL_EPS,
            num_institutions=None,
            min_num_institutions=_EXPLICIT_GROWTH_MIN_INSTITUTIONS,
            basis_years=hist_years,
            note=("一致预期机构数不足 5 家，回退到 5 年历史年度 EPS CAGR×0.6，cap 15%。"),
        )
    return ExplicitGrowthBasis(
        value=None,
        raw_growth=None,
        cap=_EXPLICIT_GROWTH_CAP,
        factor=_EXPLICIT_GROWTH_FACTOR,
        method=ExplicitGrowthMethod.UNAVAILABLE,
        num_institutions=None,
        min_num_institutions=_EXPLICIT_GROWTH_MIN_INSTITUTIONS,
        basis_years=(),
        note="一致预期机构数不足 5 家且 5 年历史 EPS 不可计算，explicit_growth 无可用值。",
    )


def compare_forecasts(
    secid: SecID,
    name: str | None,
    primary: ConsensusForecast,
    secondary: ResearchForecastAggregate,
    *,
    price: float | None = None,
    price_as_of: DateTime | None = None,
    summary_rows: Sequence[FinancialSummaryRow] | None = None,
) -> ForecastComparison:
    """Compare a primary consensus series, secondary research forecasts and local actuals."""
    effective_as_of = primary.as_of or secondary.as_of
    num_lookback_months = secondary.num_lookback_months
    window_start = secondary.window_start
    warnings: list[str] = list(secondary.warnings)
    coverage = primary.coverage_status
    if coverage is not ConsensusCoverageStatus.COVERED:
        warnings.append(f"primary_consensus_{coverage.value}")
    if primary.as_of is None:
        warnings.append("primary_consensus_as_of_missing_use_today")
    if primary.num_lookback_months is None:
        warnings.append("primary_lookback_months_missing_default_6")

    primary_by_year = {item.year: item for item in primary.forecasts}
    secondary_by_year = {item.year: item for item in secondary.years}
    all_years = sorted(set(primary_by_year) | set(secondary_by_year))
    comparison: list[ConsensusComparisonYear] = []

    for year in all_years:
        primary_item = primary_by_year.get(year)
        secondary_item = secondary_by_year.get(year)
        primary_mean = primary_item.eps_mean if primary_item else None
        secondary_mean = secondary_item.eps_mean if secondary_item else None
        secondary_median = secondary_item.eps_median if secondary_item else None
        row = ConsensusComparisonYear(
            year=year,
            num_institutions_primary=primary_item.num_institutions if primary_item else None,
            primary_eps_mean=primary_mean,
            primary_eps_min=primary_item.eps_min if primary_item else None,
            primary_eps_max=primary_item.eps_max if primary_item else None,
            num_institutions_secondary=(
                secondary_item.num_institutions if secondary_item else None
            ),
            secondary_eps_mean=secondary_mean,
            secondary_eps_median=secondary_median,
            secondary_eps_min=secondary_item.eps_min if secondary_item else None,
            secondary_eps_max=secondary_item.eps_max if secondary_item else None,
            mean_diff=_relative_diff(secondary_mean, primary_mean),
            median_diff=_relative_diff(secondary_median, primary_mean),
            primary_forward_pe=_forward_pe(price, primary_mean),
            secondary_forward_pe=_forward_pe(price, secondary_mean),
        )
        comparison.append(row)
        if row.mean_diff is not None and abs(row.mean_diff) > _DIVERGENCE_THRESHOLD:
            warnings.append(f"consensus_mean_divergence_over_10pct:{year}:{row.mean_diff}")
        if secondary_item is not None and secondary_item.num_institutions < _THIN_SAMPLE_THRESHOLD:
            warnings.append(f"thin_secondary_sample:{year}:{secondary_item.num_institutions}")

    if not comparison:
        warnings.append("no_comparable_consensus_years")

    latest_summary, latest_annual = _select_local_financials(summary_rows or [], effective_as_of)
    if summary_rows is not None and latest_summary is None:
        warnings.append("no_local_financial_summary_as_of")
    if summary_rows is not None and latest_annual is None:
        warnings.append("no_local_annual_report_as_of")

    price_date_alignment = PriceAlignmentStatus.UNKNOWN
    if price_as_of is not None:
        price_date_alignment = (
            PriceAlignmentStatus.ALIGNED
            if price_as_of.date() == effective_as_of
            else PriceAlignmentStatus.MISALIGNED
        )
        if price_date_alignment is PriceAlignmentStatus.MISALIGNED:
            warnings.append(
                f"price_date_mismatch:price={price_as_of.date().isoformat()}"
                f";consensus={effective_as_of.isoformat()}"
            )
    elif price is not None:
        warnings.append("price_as_of_missing")
    if price is None:
        warnings.append("price_unavailable_forward_pe_skipped")

    explicit_growth = derive_explicit_growth(
        primary, secondary, summary_rows or [], effective_as_of
    )
    if explicit_growth.method in (
        ExplicitGrowthMethod.HISTORICAL_EPS,
        ExplicitGrowthMethod.SECONDARY_CONSENSUS,
    ):
        warnings.append(f"explicit_growth_method:{explicit_growth.method.value}")
    if explicit_growth.value is None:
        warnings.append("explicit_growth_unavailable")
    return ForecastComparison(
        ok=True,
        secid=secid,
        name=name,
        primary_as_of=primary.as_of,
        num_lookback_months_primary=primary.num_lookback_months,
        effective_as_of=effective_as_of,
        num_lookback_months=num_lookback_months,
        window_start=window_start,
        secondary=secondary,
        comparison=comparison,
        latest_summary=latest_summary,
        latest_annual=latest_annual,
        price=price,
        price_as_of=price_as_of,
        price_date_alignment=price_date_alignment,
        warnings=warnings,
        explicit_growth=explicit_growth,
    )


__all__ = [
    "DEFAULT_LOOKBACK_MONTHS",
    "aggregate_forecasts",
    "compare_forecasts",
    "derive_explicit_growth",
]
