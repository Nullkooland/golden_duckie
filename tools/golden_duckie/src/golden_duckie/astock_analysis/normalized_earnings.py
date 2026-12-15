"""Cyclical-stock normalized earnings, PE and dividend sensitivity.

Pure functions over already-fetched financial statements and dividend events.
No network or file IO. Percentages are decimal ratios; amounts are CNY.

The central idea: for a cyclical company, trailing PE can look cheap precisely
because profit is at a cycle peak. Normalizing profit over a full-cycle window
(typically 5 annual reports) gives a comparable PE and dividend yield, and a
scenario table shows how valuation changes across profit assumptions. The
historical average is only a starting point, not a forecast.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date as Date
from datetime import timedelta as TimeDelta
from statistics import median

from golden_duckie.astock_analysis.models import (
    NormalizedEarnings,
    NormalizedEarningsScenario,
    NormalizedEarningsStatus,
    NormalizedEarningsYear,
)
from golden_duckie.astock_data.models import (
    CashflowStatementRow,
    CompanyType,
    DividendRecord,
    DividendStatus,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
)
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_money
from golden_duckie.core.parse import get_now_cn

_MIN_ANNUAL_YEARS = 3
_LOW_PE_TRAP_RATIO = 1.5
_DIVIDEND_TRAP_RATIO = 1.5
_TTM_WINDOW_DAYS = 365
_MAX_ANNUAL_YEARS = 10
_MAX_PAYOUT_RATIO = 1.5
_MAX_PROFIT_SCENARIOS = 20


def _period_key(row: FinancialSummaryRow) -> tuple[int, int]:
    period = row.period
    if period is None:
        return (0, 0)
    return (period.year, period.quarter)


def _sorted_summary(summary: Sequence[FinancialSummaryRow]) -> list[FinancialSummaryRow]:
    return sorted(summary, key=_period_key, reverse=True)


def _annual_rows_by_year(
    rows: Sequence[FinancialSummaryRow],
) -> dict[int, FinancialSummaryRow]:
    out: dict[int, FinancialSummaryRow] = {}
    for row in _sorted_summary(rows):
        period = row.period
        if period is None or not period.is_annual or period.year in out:
            continue
        out[period.year] = row
    return out


def _annual_cashflow_by_year(
    rows: Sequence[CashflowStatementRow],
) -> dict[int, CashflowStatementRow]:
    out: dict[int, CashflowStatementRow] = {}
    ordered = sorted(
        rows,
        key=lambda row: (row.period.year, row.period.quarter) if row.period else (0, 0),
        reverse=True,
    )
    for row in ordered:
        period = row.period
        if period is None or not period.is_annual or period.year in out:
            continue
        out[period.year] = row
    return out


def _find_period(
    summary: Sequence[FinancialSummaryRow], period: FiscalQuarter
) -> FinancialSummaryRow | None:
    for row in summary:
        if row.period == period:
            return row
    return None


def _compute_ttm_net_profit(summary: Sequence[FinancialSummaryRow]) -> float | None:
    ordered = _sorted_summary(summary)
    if not ordered:
        return None
    latest = ordered[0]
    latest_period = latest.period
    if latest_period is None or latest.net_profit is None:
        return None
    if latest_period.is_annual:
        return latest.net_profit
    prior_same = _find_period(ordered, latest_period.previous_year())
    last_annual = _find_period(ordered, FiscalQuarter(latest_period.year - 1, 4))
    if (
        prior_same is None
        or prior_same.net_profit is None
        or last_annual is None
        or last_annual.net_profit is None
    ):
        return None
    return latest.net_profit + last_annual.net_profit - prior_same.net_profit


def _is_implemented_dividend(row: DividendRecord) -> bool:
    if row.status is DividendStatus.IMPLEMENTED:
        return True
    if row.status in (DividendStatus.APPROVED_NOT_IMPLEMENTED, DividendStatus.PROPOSED):
        return False
    if row.ex_dividend_date is not None or row.record_date is not None:
        return True
    return bool(row.progress and "实施" in row.progress)


def _fiscal_dividends_per_share(dividends: Sequence[DividendRecord]) -> dict[int, float]:
    """Total implemented cash dividend per share attributed to its fiscal year.

    Dividend rows are keyed by report_date (fiscal period), so a fiscal year
    can contain an interim, a Q3 and an annual dividend; they must be summed to
    compare with that year's full-year EPS.
    """
    out: dict[int, float] = {}
    for row in dividends:
        if not _is_implemented_dividend(row):
            continue
        if row.report_date is None or row.cash_dividend_per_10 is None:
            continue
        if row.cash_dividend_per_10 <= 0:
            continue
        year = row.report_date.year
        out[year] = out.get(year, 0.0) + row.cash_dividend_per_10 / 10.0
    return out


def _trailing_dividend_per_share(
    dividends: Sequence[DividendRecord],
    as_of: Date,
) -> float | None:
    """Cash dividends per share with ex/record date in the trailing 12 months."""
    cutoff = as_of - TimeDelta(days=_TTM_WINDOW_DAYS)
    total = 0.0
    seen_any = False
    for row in dividends:
        if not _is_implemented_dividend(row):
            continue
        seen_any = True
        pay_date = row.ex_dividend_date or row.record_date
        if pay_date is None or pay_date <= cutoff or pay_date > as_of:
            continue
        if row.cash_dividend_per_10 is None or row.cash_dividend_per_10 <= 0:
            continue
        total += row.cash_dividend_per_10 / 10.0
    if not seen_any:
        return None
    return total


def _compute_pe(profit: float | None, market_cap: float) -> float | None:
    if profit is None or profit <= 0:
        return None
    return market_cap / profit


def _compute_eps(profit: float | None, shares: float | None) -> float | None:
    if profit is None or shares is None or shares <= 0:
        return None
    return profit / shares


def _build_year(
    fiscal_year: int,
    summary_row: FinancialSummaryRow,
    cashflow_row: CashflowStatementRow | None,
    dividend_per_share: float | None,
) -> NormalizedEarningsYear:
    net_profit = summary_row.net_profit
    assert net_profit is not None
    revenue = summary_row.revenue
    eps = summary_row.eps
    operating_cashflow = cashflow_row.operating_cashflow if cashflow_row else None
    capital_expenditure = cashflow_row.capital_expenditure if cashflow_row else None
    free_cash_flow: float | None = None
    if operating_cashflow is not None and capital_expenditure is not None:
        free_cash_flow = operating_cashflow - capital_expenditure
    cash_conversion: float | None = None
    if operating_cashflow is not None and net_profit > 0:
        cash_conversion = operating_cashflow / net_profit
    payout_ratio: float | None = None
    if dividend_per_share is not None and eps is not None and eps > 0:
        payout_ratio = dividend_per_share / eps
    return NormalizedEarningsYear(
        fiscal_year=fiscal_year,
        net_profit=net_profit,
        revenue=revenue,
        eps=eps,
        roe=summary_row.roe,
        gross_margin=summary_row.gross_margin,
        operating_cashflow=operating_cashflow,
        capital_expenditure=capital_expenditure,
        free_cash_flow=free_cash_flow,
        cash_conversion=cash_conversion,
        dividend_per_share=dividend_per_share,
        payout_ratio=payout_ratio,
    )


def _build_scenario(
    label: str,
    net_profit: float,
    *,
    market_cap: float,
    shares: float | None,
    payout_ratio: float | None,
    price: float,
) -> NormalizedEarningsScenario:
    eps = _compute_eps(net_profit, shares)
    pe = _compute_pe(net_profit, market_cap)
    dividend_per_share: float | None = None
    dividend_yield: float | None = None
    if eps is not None and eps > 0 and payout_ratio is not None:
        dividend_per_share = eps * payout_ratio
        dividend_yield = dividend_per_share / price
    return NormalizedEarningsScenario(
        label=label,
        net_profit=net_profit,
        eps=eps,
        pe=pe,
        dividend_per_share=dividend_per_share,
        dividend_yield=dividend_yield,
    )


@dataclass(frozen=True, slots=True)
class _DividendMetrics:
    current_dividend_per_share: float | None
    current_dividend_yield: float | None
    historical_payout_ratio: float | None
    adopted_payout_ratio: float | None
    normalized_dividend_per_share: float | None
    normalized_dividend_yield: float | None
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _CashflowMetrics:
    cumulative_fcf: float | None
    normalized_fcf: float | None
    normalized_fcf_yield: float | None
    normalized_ocf_to_net_profit: float | None
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _TrapMetrics:
    current_vs_normalized_profit: float | None
    low_pe_trap: bool
    high_dividend_yield_trap: bool
    warnings: tuple[str, ...]


def _validate_inputs(
    *,
    price: float,
    market_cap: float,
    num_lookback_years: int,
    payout_ratio: float | None,
    profit_scenarios: Sequence[float] | None,
) -> None:
    if not math.isfinite(price) or price <= 0:
        raise InvalidInputError("price must be a finite value > 0")
    if not math.isfinite(market_cap) or market_cap <= 0:
        raise InvalidInputError("market_cap must be a finite value > 0")
    if (
        isinstance(num_lookback_years, bool)
        or not isinstance(num_lookback_years, int)
        or not _MIN_ANNUAL_YEARS <= num_lookback_years <= _MAX_ANNUAL_YEARS
    ):
        raise InvalidInputError(
            f"num_lookback_years must be an integer between {_MIN_ANNUAL_YEARS} "
            f"and {_MAX_ANNUAL_YEARS}"
        )
    if payout_ratio is not None and (
        isinstance(payout_ratio, bool)
        or not math.isfinite(payout_ratio)
        or not 0 <= payout_ratio <= _MAX_PAYOUT_RATIO
    ):
        raise InvalidInputError(f"payout_ratio must be between 0 and {_MAX_PAYOUT_RATIO:g}")
    if profit_scenarios is not None:
        if len(profit_scenarios) > _MAX_PROFIT_SCENARIOS:
            raise InvalidInputError(
                f"profit_scenarios must contain at most {_MAX_PROFIT_SCENARIOS} values"
            )
        if any(isinstance(value, bool) or not math.isfinite(value) for value in profit_scenarios):
            raise InvalidInputError("profit_scenarios must be finite numeric values")


def _select_years(
    financial: FinancialReport,
    dividends: Sequence[DividendRecord],
    num_lookback_years: int,
) -> tuple[list[FinancialSummaryRow], list[NormalizedEarningsYear]]:
    summary_rows = _sorted_summary(financial.summary)
    annual_summary = _annual_rows_by_year(financial.summary)
    annual_cashflow = _annual_cashflow_by_year(financial.cashflow)
    fiscal_dps = _fiscal_dividends_per_share(dividends)
    window_years = sorted(annual_summary, reverse=True)[:num_lookback_years]
    years: list[NormalizedEarningsYear] = []
    for year in window_years:
        summary_row = annual_summary[year]
        if summary_row.net_profit is None:
            continue
        years.append(
            _build_year(
                year,
                summary_row,
                annual_cashflow.get(year),
                fiscal_dps.get(year),
            )
        )
    return summary_rows, years


def _industry_warnings(industry: CompanyType | None, cyclical: bool) -> list[str]:
    if industry is None:
        return ["缺少公司类型（股票文档 tags），未确认是否周期股，按通用正常化口径计算"]
    if not cyclical:
        return [f"公司类型为{industry.value}（非周期），正常化盈利口径仅作参考"]
    return []


def _normalize_reported_shares(
    shares: float, reported_shares: float | None
) -> tuple[float | None, list[str]]:
    valid = (
        reported_shares
        if reported_shares is not None and math.isfinite(reported_shares) and reported_shares > 0
        else None
    )
    if valid is None:
        return None, []
    deviation = abs(shares - valid) / valid
    if deviation <= 5e-2:
        return valid, []
    return valid, [
        f"总市值/股价隐含股本 {shares:,.0f} 与报告股本 {valid:,.0f} "
        f"偏差 {deviation:.1%}，请核对股本与市值口径"
    ]


def _derive_dividend_metrics(
    dividends: Sequence[DividendRecord],
    years: Sequence[NormalizedEarningsYear],
    *,
    price: float,
    as_of: Date,
    payout_ratio: float | None,
    normalized_eps: float | None,
    normalized_net_profit: float | None,
) -> _DividendMetrics:
    warnings: list[str] = []
    current_dividend_per_share = _trailing_dividend_per_share(dividends, as_of)
    current_dividend_yield: float | None = None
    if current_dividend_per_share is not None:
        current_dividend_yield = current_dividend_per_share / price
    else:
        warnings.append("缺少已实施分红事件，无法计算近 12 个月股息率")

    payout_pairs = [
        (year.dividend_per_share, year.eps)
        for year in years
        if year.dividend_per_share is not None and year.eps is not None
    ]
    historical_payout_ratio: float | None = None
    total_dps = sum(dps for dps, _ in payout_pairs)
    total_eps = sum(eps for _, eps in payout_pairs)
    if payout_pairs and total_eps > 0:
        historical_payout_ratio = total_dps / total_eps
        if len(payout_pairs) < len(years):
            warnings.append(
                f"仅 {len(payout_pairs)}/{len(years)} 个年报同时有分红与 EPS，"
                "历史分红率按可用年度合计计算"
            )
    else:
        warnings.append("缺少年度每股分红或 EPS，无法计算历史分红率")

    adopted_payout_ratio = payout_ratio if payout_ratio is not None else historical_payout_ratio
    normalized_dividend_per_share: float | None = None
    normalized_dividend_yield: float | None = None
    if normalized_eps is not None and adopted_payout_ratio is not None and normalized_eps > 0:
        normalized_dividend_per_share = normalized_eps * adopted_payout_ratio
        normalized_dividend_yield = normalized_dividend_per_share / price
    elif normalized_net_profit is not None and adopted_payout_ratio is None:
        warnings.append("缺少历史分红率且未提供 payout_ratio，无法计算正常化股息率")

    return _DividendMetrics(
        current_dividend_per_share=current_dividend_per_share,
        current_dividend_yield=current_dividend_yield,
        historical_payout_ratio=historical_payout_ratio,
        adopted_payout_ratio=adopted_payout_ratio,
        normalized_dividend_per_share=normalized_dividend_per_share,
        normalized_dividend_yield=normalized_dividend_yield,
        warnings=tuple(warnings),
    )


def _derive_cashflow_metrics(
    years: Sequence[NormalizedEarningsYear],
    *,
    market_cap: float,
) -> _CashflowMetrics:
    warnings: list[str] = []
    fcf_values = [year.free_cash_flow for year in years if year.free_cash_flow is not None]
    cumulative_fcf: float | None = None
    normalized_fcf: float | None = None
    normalized_fcf_yield: float | None = None
    if fcf_values:
        cumulative_fcf = sum(fcf_values)
        normalized_fcf = cumulative_fcf / len(fcf_values)
        normalized_fcf_yield = normalized_fcf / market_cap
    if len(fcf_values) < _MIN_ANNUAL_YEARS:
        warnings.append(
            f"经营现金流/资本开支齐全的年报仅 {len(fcf_values)} 期（至少 3 期），"
            "自由现金流口径不完整"
        )
    paired_cf = [
        (year.operating_cashflow, year.net_profit)
        for year in years
        if year.operating_cashflow is not None
    ]
    normalized_ocf_to_net_profit: float | None = None
    paired_ocf = sum(ocf for ocf, _ in paired_cf)
    paired_profit = sum(profit for _, profit in paired_cf)
    if paired_cf and paired_profit > 0:
        normalized_ocf_to_net_profit = paired_ocf / paired_profit
    return _CashflowMetrics(
        cumulative_fcf=cumulative_fcf,
        normalized_fcf=normalized_fcf,
        normalized_fcf_yield=normalized_fcf_yield,
        normalized_ocf_to_net_profit=normalized_ocf_to_net_profit,
        warnings=tuple(warnings),
    )


def _derive_trap_metrics(
    *,
    ttm_net_profit: float | None,
    normalized_net_profit: float | None,
    ttm_pe: float | None,
    normalized_pe: float | None,
    current_dividend_yield: float | None,
    normalized_dividend_yield: float | None,
    num_lookback_years: int,
) -> _TrapMetrics:
    warnings: list[str] = []
    current_vs_normalized_profit: float | None = None
    if (
        ttm_net_profit is not None
        and normalized_net_profit is not None
        and normalized_net_profit > 0
    ):
        current_vs_normalized_profit = ttm_net_profit / normalized_net_profit

    low_pe_trap = False
    if ttm_pe is not None and normalized_pe is not None:
        low_pe_trap = normalized_pe >= ttm_pe * _LOW_PE_TRAP_RATIO
    if low_pe_trap:
        warnings.append(
            f"当前 TTM 归母净利润 {format_money(ttm_net_profit)} 为 "
            f"{num_lookback_years} 年正常化盈利 "
            f"{format_money(normalized_net_profit)} 的 {current_vs_normalized_profit:.2f} 倍；"
            f"TTM PE {ttm_pe:.2f}x 显著低于正常化 PE {normalized_pe:.2f}x，"
            "低市盈率来自周期高点盈利而非股价便宜（周期股低 PE 陷阱）"
        )
    elif (
        current_vs_normalized_profit is not None
        and current_vs_normalized_profit <= 0.6
        and ttm_pe is not None
        and normalized_pe is not None
    ):
        warnings.append(
            f"当前 TTM 归母净利润仅为正常化盈利的 {current_vs_normalized_profit:.2f} 倍，"
            f"TTM PE {ttm_pe:.2f}x 高于正常化 PE {normalized_pe:.2f}x，处于周期低位"
        )

    high_dividend_yield_trap = False
    if (
        current_dividend_yield is not None
        and normalized_dividend_yield is not None
        and current_dividend_yield > 0
        and (
            normalized_dividend_yield <= 0
            or current_dividend_yield >= normalized_dividend_yield * _DIVIDEND_TRAP_RATIO
        )
    ):
        high_dividend_yield_trap = True
        warnings.append(
            f"近 12 个月股息率 {current_dividend_yield:.2%} 显著高于正常化股息率 "
            f"{normalized_dividend_yield:.2%}；高股息率可能来自周期高点分红，"
            "不能直接当作未来每年可领取的养老现金流（高股息率陷阱）"
        )
    return _TrapMetrics(
        current_vs_normalized_profit=current_vs_normalized_profit,
        low_pe_trap=low_pe_trap,
        high_dividend_yield_trap=high_dividend_yield_trap,
        warnings=tuple(warnings),
    )


def _build_scenarios(
    *,
    latest_annual_net_profit: float | None,
    ttm_net_profit: float | None,
    has_enough_years: bool,
    normalized_net_profit: float | None,
    median_net_profit: float | None,
    profits: Sequence[float],
    profit_scenarios: Sequence[float] | None,
    market_cap: float,
    shares: float,
    adopted_payout_ratio: float | None,
    price: float,
) -> list[NormalizedEarningsScenario]:
    levels: list[tuple[str, float]] = []
    if latest_annual_net_profit is not None:
        levels.append(("最新年报", latest_annual_net_profit))
    if ttm_net_profit is not None:
        levels.append(("TTM 滚动", ttm_net_profit))
    if has_enough_years and normalized_net_profit is not None and median_net_profit is not None:
        levels.append(("历史最低", min(profits)))
        levels.append(("历史中位", median_net_profit))
        levels.append(("正常化均值", normalized_net_profit))
        levels.append(("历史最高", max(profits)))
    for index, level in enumerate(profit_scenarios or [], start=1):
        levels.append((f"自定义 {index}", float(level)))
    return [
        _build_scenario(
            label,
            net_profit,
            market_cap=market_cap,
            shares=shares,
            payout_ratio=adopted_payout_ratio,
            price=price,
        )
        for label, net_profit in levels
    ]


def _derive_status(
    *,
    normalized_net_profit: float | None,
    low_pe_trap: bool,
    high_dividend_yield_trap: bool,
    normalized_fcf: float | None,
    normalized_ocf_to_net_profit: float | None,
) -> tuple[NormalizedEarningsStatus, bool]:
    if normalized_net_profit is None:
        return NormalizedEarningsStatus.INSUFFICIENT, False
    if (
        low_pe_trap
        or high_dividend_yield_trap
        or (normalized_fcf is not None and normalized_fcf < 0)
        or (normalized_ocf_to_net_profit is not None and normalized_ocf_to_net_profit < 0.7)
    ):
        return NormalizedEarningsStatus.WARN, True
    return NormalizedEarningsStatus.OK, True


def compute_normalized_earnings(
    financial: FinancialReport,
    dividends: Sequence[DividendRecord],
    *,
    price: float,
    market_cap: float,
    as_of: Date | None = None,
    reported_shares: float | None = None,
    num_lookback_years: int = 5,
    payout_ratio: float | None = None,
    profit_scenarios: Sequence[float] | None = None,
    currency: str = "CNY",
) -> NormalizedEarnings:
    """Compute normalized profit, PE and dividend sensitivity for cyclicals.

    Parameters
    ----------
    financial:
        Financial report bundle; annual summary rows supply 归母净利润/EPS/ROE/
        毛利率 and annual cashflow rows supply OCF and capex.
    dividends:
        Dividend event rows; implemented events are grouped by fiscal year for
        payout history and by ex/record date for trailing-twelve-month yield.
    price, market_cap:
        Current quote price and total market cap in CNY; shares are derived
        as market_cap / price (cross-checked against reported_shares).
    num_lookback_years:
        Window of latest annual reports used for the normalized average (>=3).
    payout_ratio:
        Optional payout assumption for normalized dividend; omitted uses the
        window's aggregate historical payout (sum DPS / sum EPS).
    profit_scenarios:
        Extra annual net-profit levels in CNY for the sensitivity table; the
        default table always includes latest annual, TTM, historical min,
        median, normalized mean and max.
    """
    _validate_inputs(
        price=price,
        market_cap=market_cap,
        num_lookback_years=num_lookback_years,
        payout_ratio=payout_ratio,
        profit_scenarios=profit_scenarios,
    )

    resolved_as_of = as_of or get_now_cn().date()
    shares = market_cap / price
    industry = financial.industry
    cyclical = industry is CompanyType.CYCLICAL
    summary_rows, years = _select_years(financial, dividends, num_lookback_years)

    warnings = _industry_warnings(industry, cyclical)
    reported_shares, share_warnings = _normalize_reported_shares(shares, reported_shares)
    warnings.extend(share_warnings)

    profits = [year.net_profit for year in years]
    has_enough_years = len(profits) >= _MIN_ANNUAL_YEARS
    normalized_net_profit = sum(profits) / len(profits) if has_enough_years else None
    median_net_profit = float(median(profits)) if has_enough_years else None
    normalized_eps = _compute_eps(normalized_net_profit, shares)
    normalized_pe = _compute_pe(normalized_net_profit, market_cap)

    latest_annual_net_profit = years[0].net_profit if years else None
    latest_annual_eps = _compute_eps(latest_annual_net_profit, shares)
    latest_annual_pe = _compute_pe(latest_annual_net_profit, market_cap)
    median_eps = _compute_eps(median_net_profit, shares)
    median_pe = _compute_pe(median_net_profit, market_cap)

    ttm_net_profit = _compute_ttm_net_profit(summary_rows)
    ttm_eps = _compute_eps(ttm_net_profit, shares)
    ttm_pe = _compute_pe(ttm_net_profit, market_cap)
    if ttm_net_profit is None:
        warnings.append(
            "无法计算 TTM 归母净利润（缺少上年同期或上年年报），当前估值参考最新年报口径"
        )

    dividend = _derive_dividend_metrics(
        dividends,
        years,
        price=price,
        as_of=resolved_as_of,
        payout_ratio=payout_ratio,
        normalized_eps=normalized_eps,
        normalized_net_profit=normalized_net_profit,
    )
    warnings.extend(dividend.warnings)

    cashflow = _derive_cashflow_metrics(years, market_cap=market_cap)
    warnings.extend(cashflow.warnings)

    traps = _derive_trap_metrics(
        ttm_net_profit=ttm_net_profit,
        normalized_net_profit=normalized_net_profit,
        ttm_pe=ttm_pe,
        normalized_pe=normalized_pe,
        current_dividend_yield=dividend.current_dividend_yield,
        normalized_dividend_yield=dividend.normalized_dividend_yield,
        num_lookback_years=num_lookback_years,
    )
    warnings.extend(traps.warnings)

    if cashflow.cumulative_fcf is not None and cashflow.cumulative_fcf < 0:
        warnings.append(
            "窗口期累计自由现金流为负，账面利润未能转化为可分配现金，分红可持续性需复核"
        )
    if (
        cashflow.normalized_ocf_to_net_profit is not None
        and cashflow.normalized_ocf_to_net_profit < 0.7
    ):
        warnings.append(
            f"窗口期经营现金流/净利润仅 {cashflow.normalized_ocf_to_net_profit:.2f}（< 0.7），"
            "利润现金含量偏弱"
        )
    warnings.append(
        "现金流量表资本开支包含扩张性投入，未区分维持性/扩张性资本开支，自由现金流为保守简化口径"
    )

    scenarios = _build_scenarios(
        latest_annual_net_profit=latest_annual_net_profit,
        ttm_net_profit=ttm_net_profit,
        has_enough_years=has_enough_years,
        normalized_net_profit=normalized_net_profit,
        median_net_profit=median_net_profit,
        profits=profits,
        profit_scenarios=profit_scenarios,
        market_cap=market_cap,
        shares=shares,
        adopted_payout_ratio=dividend.adopted_payout_ratio,
        price=price,
    )
    status, ok = _derive_status(
        normalized_net_profit=normalized_net_profit,
        low_pe_trap=traps.low_pe_trap,
        high_dividend_yield_trap=traps.high_dividend_yield_trap,
        normalized_fcf=cashflow.normalized_fcf,
        normalized_ocf_to_net_profit=cashflow.normalized_ocf_to_net_profit,
    )
    if normalized_net_profit is None:
        warnings.insert(
            0,
            f"可用年报仅 {len(years)} 期（至少 3 期），正常化盈利不成立；"
            "不要用单年或两三年数据外推周期中枢",
        )

    if normalized_net_profit is None:
        return NormalizedEarnings(
            ok=False,
            secid=financial.secid,
            status=NormalizedEarningsStatus.INSUFFICIENT,
            name=financial.name,
            industry=industry,
            currency=currency,
            as_of=resolved_as_of,
            price=price,
            market_cap=market_cap,
            shares=shares,
            reported_shares=reported_shares,
            num_lookback_years=num_lookback_years,
            years=years,
            warnings=warnings,
        )
    if latest_annual_net_profit is None or latest_annual_eps is None or latest_annual_pe is None:
        raise AssertionError("normalized earnings exists only when latest annual data exists")
    if normalized_eps is None or normalized_pe is None:
        raise AssertionError("normalized earnings exists only when shares are positive")
    if median_net_profit is None or median_eps is None or median_pe is None:
        raise AssertionError("normalized earnings exists only when median data exists")
    return NormalizedEarnings(
        ok=ok,
        secid=financial.secid,
        status=status,
        name=financial.name,
        industry=industry,
        currency=currency,
        as_of=resolved_as_of,
        price=price,
        market_cap=market_cap,
        shares=shares,
        reported_shares=reported_shares,
        num_lookback_years=num_lookback_years,
        years=years,
        warnings=warnings,
        latest_annual_net_profit=latest_annual_net_profit,
        latest_annual_eps=latest_annual_eps,
        latest_annual_pe=latest_annual_pe,
        ttm_net_profit=ttm_net_profit,
        ttm_eps=ttm_eps,
        ttm_pe=ttm_pe,
        normalized_net_profit=normalized_net_profit,
        normalized_eps=normalized_eps,
        normalized_pe=normalized_pe,
        median_net_profit=median_net_profit,
        median_eps=median_eps,
        median_pe=median_pe,
        current_dividend_per_share=dividend.current_dividend_per_share,
        current_dividend_yield=dividend.current_dividend_yield,
        historical_payout_ratio=dividend.historical_payout_ratio,
        adopted_payout_ratio=dividend.adopted_payout_ratio,
        normalized_dividend_per_share=dividend.normalized_dividend_per_share,
        normalized_dividend_yield=dividend.normalized_dividend_yield,
        normalized_fcf=cashflow.normalized_fcf,
        normalized_fcf_yield=cashflow.normalized_fcf_yield,
        cumulative_fcf=cashflow.cumulative_fcf,
        normalized_ocf_to_net_profit=cashflow.normalized_ocf_to_net_profit,
        current_vs_normalized_profit=traps.current_vs_normalized_profit,
        low_pe_trap=traps.low_pe_trap,
        high_dividend_yield_trap=traps.high_dividend_yield_trap,
        cyclical=cyclical,
        scenarios=scenarios,
    )
