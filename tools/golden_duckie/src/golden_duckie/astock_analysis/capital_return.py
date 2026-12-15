"""NOPAT / ROIC / WACC over fetched financial statements.

Pure functions: callers fetch FinancialReport and BalanceDetail first.
The default NOPAT basis strips financing, investment income, fair-value changes,
other income and asset-disposal gains from operating profit when those fields
are available; otherwise it falls back to the reported operating_profit +
finance_expense EBIT proxy and records the gap in warnings. WACC is a
current-market CAPM snapshot for ROIC-WACC spreads and sensitivity analysis; it
is not automatically a terminal-value discount rate, especially when the beta
estimate has low R-squared or is near zero/negative.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date as Date

import polars as pl

from golden_duckie.astock_analysis.models import (
    NOPAT_ROIC,
    WACC,
    AHMarketMetrics,
    BetaProvenance,
    CapitalReturn,
    CapitalReturnStatus,
    CapitalWarning,
    CapitalWarningSeverity,
    CostOfDebtSource,
    NOPATBasis,
    TaxRateSource,
)
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BalanceSheetDetailRow,
    CompanyType,
    FinancialReport,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.core.parse import parse_rounded_float
from golden_duckie.core.types import SecID

_CORE_ADJUSTMENTS: tuple[str, ...] = (
    "investment_income",
    "fair_value_change_income",
    "other_income",
    "asset_disposal_income",
)
_MAX_NORMALIZED_YEARS = 5
_MIN_NORMALIZED_YEARS = 3
_STATUTORY_TAX_RATE = 0.25
_WARNING_SEVERITY: dict[str, CapitalWarningSeverity] = {
    "china_erp_defaulted": CapitalWarningSeverity.INFO,
    "financial_institution_standard_nopat_roic_not_applicable": (
        CapitalWarningSeverity.NOT_APPLICABLE
    ),
    "financial_institution_standard_wacc_not_applicable": (CapitalWarningSeverity.NOT_APPLICABLE),
    "a_plus_h_equity_market_cap_split": CapitalWarningSeverity.INFO,
    "a_plus_h_share_structure_unavailable": CapitalWarningSeverity.INFO,
    "a_plus_h_equity_market_cap_unavailable": CapitalWarningSeverity.WARNING,
    "a_plus_h_equity_market_cap_failed": CapitalWarningSeverity.WARNING,
    "core_ebit_adjustments_missing": CapitalWarningSeverity.WARNING,
    "effective_tax_rate_out_of_range_or_pretax_nonpositive": CapitalWarningSeverity.WARNING,
    "ttm_tax_or_pretax_missing": CapitalWarningSeverity.WARNING,
    "limit_hit_or_extreme_return_ratio_high": CapitalWarningSeverity.WARNING,
    "normalized_roic_needs_at_least_3_annual_periods": CapitalWarningSeverity.INFO,
    "no_interest_bearing_debt": CapitalWarningSeverity.INFO,
}
_WARNING_MESSAGES: dict[str, str] = {
    "china_erp_defaulted": "使用内置默认中国 ERP（含 as_of），不由用户配置。",
    "financial_institution_standard_nopat_roic_not_applicable": (
        "金融企业不适用标准 NOPAT/ROIC，请用 ROE/ROTE、CET1、NIM 等银行指标。"
    ),
    "financial_institution_standard_wacc_not_applicable": (
        "金融企业不适用标准 WACC，请用股权成本/ROTE 与监管资本指标。"
    ),
    "a_plus_h_equity_market_cap_split": (
        "A+H 股权市值按 A/H 股本拆分并以 HKD/CNY 换算；明细见 A/H 快照。"
    ),
    "a_plus_h_share_structure_unavailable": "A+H 股本结构不可用，回退使用行情总市值。",
    "a_plus_h_equity_market_cap_unavailable": "A+H 拆分市值不可用，回退使用行情总市值。",
    "a_plus_h_equity_market_cap_failed": "A+H 拆分计算失败，回退使用行情总市值。",
    "core_ebit_adjustments_missing": "核心 EBIT 调整字段缺失，回退 reported EBIT + 财务费用口径。",
    "effective_tax_rate_out_of_range_or_pretax_nonpositive": (
        "TTM 有效税率超出合理区间或税前利润非正，回退 25% 法定税率。"
    ),
    "ttm_tax_or_pretax_missing": "TTM 税费或税前利润缺失，回退 25% 法定税率。",
    "limit_hit_or_extreme_return_ratio_high": "Beta 估计区间存在极端收益占比偏高，估计值需谨慎。",
    "normalized_roic_needs_at_least_3_annual_periods": (
        "正常化 ROIC 至少需要 3 个年报期，当前不足。"
    ),
    "no_interest_bearing_debt": "无有息负债，WACC 等于股权成本。",
}


def build_warning_details(warnings: Sequence[str]) -> list[CapitalWarning]:
    """Attach severity and a uniform explanation to raw capital-return warnings."""
    details: list[CapitalWarning] = []
    for raw in warnings:
        code, _, _remainder = raw.partition(";")
        code = code.strip()
        severity = _WARNING_SEVERITY.get(code, CapitalWarningSeverity.WARNING)
        message = _WARNING_MESSAGES.get(
            code, "见 detail 原文；该警告由输入数据缺口或口径回退触发。"
        )
        details.append(CapitalWarning(code=code, severity=severity, message=message, detail=raw))
    return details


@dataclass(frozen=True, slots=True)
class _EBIT_TTM:
    reported: float | None
    core: float | None
    warnings: list[str]


@dataclass(frozen=True, slots=True)
class _TaxRate:
    rate: float
    source: TaxRateSource
    warnings: list[str]


def _row_map[T](rows: Sequence[T]) -> dict[FiscalQuarter, T]:
    out: dict[FiscalQuarter, T] = {}
    for row in rows:
        period = getattr(row, "period", None)
        if isinstance(period, FiscalQuarter) and period not in out:
            out[period] = row
    return out


def _latest_period(rows: Sequence[IncomeStatementRow]) -> FiscalQuarter | None:
    periods = [row.period for row in rows if isinstance(row.period, FiscalQuarter)]
    return max(periods, key=lambda p: (p.year, p.quarter)) if periods else None


def _ttm_value(
    rows: Sequence[IncomeStatementRow],
    latest: FiscalQuarter,
    attr: str,
) -> float | None:
    by_period = _row_map(rows)
    current = by_period.get(latest)
    if current is None:
        return None
    value = getattr(current, attr)
    if value is None:
        return None
    if latest.quarter == 4:
        return float(value)
    prior_fy = by_period.get(FiscalQuarter(latest.year - 1, 4))
    prior_same = by_period.get(FiscalQuarter(latest.year - 1, latest.quarter))
    if prior_fy is None or prior_same is None:
        return None
    a = getattr(prior_fy, attr)
    b = getattr(prior_same, attr)
    if a is None or b is None:
        return None
    return float(value) + float(a) - float(b)


def _ttm_ebit(rows: Sequence[IncomeStatementRow], latest: FiscalQuarter) -> _EBIT_TTM:
    op = _ttm_value(rows, latest, "operating_profit")
    fin = _ttm_value(rows, latest, "finance_expense")
    warnings: list[str] = []
    if op is None or fin is None:
        return _EBIT_TTM(
            reported=None,
            core=None,
            warnings=["operating_profit_or_finance_expense_missing_for_ttm"],
        )
    adjustment_values = {attr: _ttm_value(rows, latest, attr) for attr in _CORE_ADJUSTMENTS}
    missing = [attr for attr, value in adjustment_values.items() if value is None]
    if missing:
        warnings.append("core_ebit_adjustments_missing: " + ",".join(missing))
    reported = float(op) + float(fin)
    core = reported - math.fsum(
        float(value) if value is not None else 0.0 for value in adjustment_values.values()
    )
    return _EBIT_TTM(reported=reported, core=core, warnings=warnings)


def _tax_rate(rows: Sequence[IncomeStatementRow], latest: FiscalQuarter) -> _TaxRate:
    warnings: list[str] = []
    tax = _ttm_value(rows, latest, "income_tax")
    pretax = _ttm_value(rows, latest, "total_profit")
    if tax is not None and pretax is not None:
        if pretax > 0:
            rate_value = tax / pretax
            if math.isfinite(rate_value) and 0.0 <= rate_value <= 0.30:
                return _TaxRate(rate_value, TaxRateSource.TTM_EFFECTIVE, warnings)
        warnings.append("effective_tax_rate_out_of_range_or_pretax_nonpositive;fallback_25pct")
    else:
        warnings.append("ttm_tax_or_pretax_missing;fallback_25pct")
    return _TaxRate(_STATUTORY_TAX_RATE, TaxRateSource.STATUTORY_25PCT, warnings)


def _invested_capital(row: BalanceSheetDetailRow | None) -> float | None:
    if row is None:
        return None
    if row.total_equity is None or row.interest_bearing_debt is None or row.cash is None:
        return None
    return float(row.total_equity) + float(row.interest_bearing_debt) - float(row.cash)


def _find_balance_row(
    rows: Sequence[BalanceSheetDetailRow], period: FiscalQuarter | None
) -> BalanceSheetDetailRow | None:
    if period is None:
        return rows[0] if rows else None
    for row in rows:
        if row.period == period:
            return row
    return None


def _period_year(row: IncomeStatementRow | BalanceSheetDetailRow) -> int:
    period = row.period
    return period.year if period is not None else 0


def _annual_roics(
    financial: FinancialReport,
    balance: BalanceDetail,
) -> list[float]:
    annual_rows = sorted(
        (
            row
            for row in financial.income
            if isinstance(row.period, FiscalQuarter) and row.period.quarter == 4
        ),
        key=lambda row: row.period.year if row.period is not None else 0,
        reverse=True,
    )[:_MAX_NORMALIZED_YEARS]
    if not annual_rows:
        return []
    income_frame = pl.DataFrame(
        [
            {
                "year": _period_year(row),
                "operating_profit": row.operating_profit,
                "finance_expense": row.finance_expense,
                "income_tax": row.income_tax,
                "total_profit": row.total_profit,
                **{attr: getattr(row, attr, None) for attr in _CORE_ADJUSTMENTS},
            }
            for row in annual_rows
        ]
    ).lazy()
    balance_frame = pl.DataFrame(
        [
            {
                "year": _period_year(row),
                "ic": _invested_capital(row),
            }
            for row in balance.rows
            if isinstance(row.period, FiscalQuarter) and row.period.quarter == 4
        ]
    ).lazy()
    ebit_expr = pl.col("operating_profit") + pl.col("finance_expense")
    for attr in _CORE_ADJUSTMENTS:
        ebit_expr = ebit_expr - pl.col(attr).fill_null(0.0)
    rate_raw = pl.col("income_tax") / pl.col("total_profit")
    rate_expr = (
        pl.when((pl.col("total_profit") > 0) & rate_raw.is_between(0.0, 0.30))
        .then(rate_raw)
        .otherwise(_STATUTORY_TAX_RATE)
    )
    roics = (
        income_frame.join(
            balance_frame.unique(subset=["year"], keep="first"),
            on="year",
            how="inner",
        )
        .filter(
            pl.col("operating_profit").is_not_null()
            & pl.col("finance_expense").is_not_null()
            & pl.col("income_tax").is_not_null()
            & pl.col("total_profit").is_not_null()
            & pl.col("ic").is_not_null()
        )
        .select((ebit_expr * (1.0 - rate_expr) / pl.col("ic")).alias("roic"))
        .filter(pl.col("roic").is_not_null() & pl.col("roic").is_finite())
        .collect()["roic"]
        .to_list()
    )
    return [float(v) for v in roics]


def compute_nopat_roic(
    secid: SecID,
    financial: FinancialReport,
    balance: BalanceDetail,
) -> NOPAT_ROIC:
    """Compute TTM NOPAT / ROIC and annual/normalized cross-checks."""
    warnings: list[str] = []
    industry = financial.industry
    latest = _latest_period(financial.income)
    latest_row = _row_map(financial.income).get(latest) if latest is not None else None
    as_of = latest_row.report_date if latest_row is not None else None
    if industry == CompanyType.FINANCIAL:
        return _not_applicable_roic(secid, financial.name, as_of, industry)
    if latest is None or latest_row is None:
        return _insufficient_roic(secid, financial.name, as_of, industry, "income rows missing")

    ebit_estimate = _ttm_ebit(financial.income, latest)
    ebit_reported = ebit_estimate.reported
    ebit_core = ebit_estimate.core
    warnings.extend(ebit_estimate.warnings)
    ebit = ebit_core if ebit_core is not None else ebit_reported
    basis = NOPATBasis.CORE
    if ebit_core is None or all(
        _ttm_value(financial.income, latest, attr) is None for attr in _CORE_ADJUSTMENTS
    ):
        basis = NOPATBasis.REPORTED
    tax_estimate = _tax_rate(financial.income, latest)
    tax_rate = tax_estimate.rate
    tax_source = tax_estimate.source
    warnings.extend(tax_estimate.warnings)

    balance_latest = _find_balance_row(balance.rows, latest)
    ic_end = _invested_capital(balance_latest)
    if ic_end is None:
        warnings.append("invested_capital_missing_for_latest_period")
    prior_period = FiscalQuarter(latest.year - 1, latest.quarter)
    prior_balance = _find_balance_row(balance.rows, prior_period)
    if prior_balance is None and latest.quarter != 4:
        prior_balance = _find_balance_row(balance.rows, FiscalQuarter(latest.year - 1, 4))
    ic_prior = _invested_capital(prior_balance)
    if ic_prior is None and ic_end is not None:
        warnings.append("prior_invested_capital_missing;using_ending_ic")

    nopat = None if ebit is None else ebit * (1.0 - tax_rate)
    if ic_end is not None:
        ic_avg = (ic_end + ic_prior) / 2.0 if ic_prior is not None else ic_end
    else:
        ic_avg = None
    roic_ttm = nopat / ic_avg if ic_avg is not None and ic_avg > 0.0 and nopat is not None else None
    annual_roics = _annual_roics(financial, balance)
    roic_fy = annual_roics[0] if annual_roics else None
    roic_normalized = (
        math.fsum(annual_roics) / len(annual_roics)
        if len(annual_roics) >= _MIN_NORMALIZED_YEARS
        else None
    )
    if roic_normalized is None and annual_roics:
        warnings.append("normalized_roic_needs_at_least_3_annual_periods")

    status = (
        CapitalReturnStatus.OK
        if roic_ttm is not None and nopat is not None
        else CapitalReturnStatus.INSUFFICIENT_DATA
    )
    return NOPAT_ROIC(
        ok=status is CapitalReturnStatus.OK,
        secid=secid,
        name=financial.name,
        as_of=as_of,
        industry=industry,
        status=status,
        nopat_basis=basis,
        ebit_ttm=ebit,
        ebit_reported_ttm=ebit_reported,
        ebit_core_ttm=ebit_core,
        effective_tax_rate=round(tax_rate, 4),
        tax_rate_source=tax_source,
        nopat_ttm=nopat,
        invested_capital_end=ic_end,
        invested_capital_avg=ic_avg,
        roic_ttm=parse_rounded_float(roic_ttm, 4),
        roic_fy=parse_rounded_float(roic_fy, 4),
        roic_normalized=parse_rounded_float(roic_normalized, 4),
        warnings=warnings,
    )


def compute_ah_market_metrics(
    *,
    a_price: float | None,
    h_price: float | None,
    hkd_cny_rate: float | None,
    a_shares: float | None = None,
    h_shares: float | None = None,
) -> AHMarketMetrics:
    """Compute FX-adjusted H price, A/H premium and split A/H market caps."""
    if a_price is not None and h_price is not None and a_price > 0 and h_price > 0:
        raw_ratio: float | None = round(a_price / h_price, 4)
    else:
        raw_ratio = None
    h_price_cny: float | None = None
    premium: float | None = None
    a_cap: float | None = None
    h_cap: float | None = None
    combined: float | None = None
    if (
        a_price is not None
        and h_price is not None
        and hkd_cny_rate is not None
        and a_price > 0
        and h_price > 0
        and hkd_cny_rate > 0
    ):
        h_price_cny = round(h_price * hkd_cny_rate, 4)
        premium = round(a_price / (h_price * hkd_cny_rate) - 1.0, 4)
        if (
            a_shares is not None
            and h_shares is not None
            and a_shares >= 0
            and h_shares >= 0
            and (a_shares + h_shares) > 0
        ):
            a_cap = a_price * a_shares
            h_cap = h_price * hkd_cny_rate * h_shares
            combined = a_cap + h_cap
    return AHMarketMetrics(
        raw_price_ratio=raw_ratio,
        h_price_cny=h_price_cny,
        a_h_premium=premium,
        a_market_cap_cny=a_cap,
        h_market_cap_cny=h_cap,
        combined_market_cap_cny=combined,
    )


def compute_wacc(
    secid: SecID,
    *,
    name: str | None,
    as_of: Date | None,
    industry: CompanyType | None,
    market_value_equity: float | None,
    interest_bearing_debt: float | None,
    tax_rate: float | None,
    risk_free: float | None,
    equity_risk_premium: float,
    beta: float | None,
    beta_source: BetaProvenance,
    cost_of_debt: float | None,
    cost_of_debt_source: CostOfDebtSource,
    warnings: Sequence[str] = (),
) -> WACC:
    """Compute WACC from supplied market/debt/rate inputs."""
    out_warnings = list(warnings)
    if industry == CompanyType.FINANCIAL:
        return _not_applicable_wacc(
            secid,
            name,
            as_of,
            industry,
            risk_free,
            equity_risk_premium,
            beta,
            beta_source,
        )
    if market_value_equity is None or market_value_equity <= 0 or risk_free is None or beta is None:
        return _insufficient_wacc(
            secid,
            name,
            as_of,
            industry,
            risk_free,
            equity_risk_premium,
            beta,
            beta_source,
            out_warnings,
        )
    beta_used = beta
    if beta_used < 0:
        out_warnings.append(
            f"negative_beta_floored_to_zero;raw_beta={parse_rounded_float(beta_used, 4)}"
        )
        beta_used = 0.0
    debt = interest_bearing_debt if interest_bearing_debt is not None else 0.0
    if interest_bearing_debt is None:
        out_warnings.append("interest_bearing_debt_missing;treated_as_zero")
    equity = float(market_value_equity)
    if tax_rate is None:
        out_warnings.append("tax_rate_missing;using_25pct_for_wacc")
    if debt <= 0:
        out_warnings.append("no_interest_bearing_debt;wacc_equals_cost_of_equity")
    elif cost_of_debt is None:
        out_warnings.append("cost_of_debt_missing;not_computable")
    debt_pos = max(float(debt), 0.0)
    capital = equity + debt_pos
    tax_rate = float(tax_rate) if tax_rate is not None else _STATUTORY_TAX_RATE
    cost_of_equity = float(risk_free) + float(beta_used) * float(equity_risk_premium)
    equity_weight = equity / capital
    debt_weight = debt_pos / capital
    rd = None if debt_pos <= 0 else cost_of_debt
    if debt_pos <= 0:
        wacc = cost_of_equity
    elif cost_of_debt is None:
        wacc = None
    else:
        wacc = equity_weight * cost_of_equity + debt_weight * float(cost_of_debt) * (1.0 - tax_rate)
    if capital <= 0:
        return _insufficient_wacc(
            secid,
            name,
            as_of,
            industry,
            risk_free,
            equity_risk_premium,
            beta,
            beta_source,
            out_warnings,
        )
    status = CapitalReturnStatus.OK if wacc is not None else CapitalReturnStatus.INSUFFICIENT_DATA
    return WACC(
        ok=status is CapitalReturnStatus.OK,
        secid=secid,
        name=name,
        as_of=as_of,
        industry=industry,
        status=status,
        risk_free=parse_rounded_float(risk_free, 4),
        equity_risk_premium=equity_risk_premium,
        beta=parse_rounded_float(beta_used, 3),
        beta_source=beta_source,
        cost_of_equity=parse_rounded_float(cost_of_equity, 4),
        cost_of_debt=parse_rounded_float(rd, 4),
        cost_of_debt_source=cost_of_debt_source,
        effective_tax_rate=parse_rounded_float(tax_rate, 4),
        market_value_equity=parse_rounded_float(equity),
        interest_bearing_debt=parse_rounded_float(debt),
        equity_weight=parse_rounded_float(equity_weight, 4),
        debt_weight=parse_rounded_float(debt_weight, 4),
        wacc=parse_rounded_float(wacc, 4),
        warnings=out_warnings,
    )


def compute_return(
    secid: SecID,
    *,
    name: str | None,
    financial: FinancialReport,
    balance: BalanceDetail,
    wacc: WACC,
) -> CapitalReturn:
    roic = compute_nopat_roic(secid, financial, balance)
    return CapitalReturn(
        ok=roic.ok or wacc.ok,
        secid=secid,
        name=name,
        roic=roic,
        wacc=wacc,
    )


def _not_applicable_roic(
    secid: SecID,
    name: str | None,
    as_of: Date | None,
    industry: CompanyType | None,
) -> NOPAT_ROIC:
    warnings = ["financial_institution_standard_nopat_roic_not_applicable"]
    return NOPAT_ROIC(
        ok=False,
        secid=secid,
        name=name,
        as_of=as_of,
        industry=industry,
        status=CapitalReturnStatus.NOT_APPLICABLE,
        nopat_basis=NOPATBasis.NOT_APPLICABLE,
        ebit_ttm=None,
        ebit_reported_ttm=None,
        ebit_core_ttm=None,
        effective_tax_rate=None,
        tax_rate_source=TaxRateSource.NOT_APPLICABLE,
        nopat_ttm=None,
        invested_capital_end=None,
        invested_capital_avg=None,
        roic_ttm=None,
        roic_fy=None,
        roic_normalized=None,
        warnings=warnings,
    )


def _insufficient_roic(
    secid: SecID,
    name: str | None,
    as_of: Date | None,
    industry: CompanyType | None,
    reason: str,
) -> NOPAT_ROIC:
    warnings = [reason]
    return NOPAT_ROIC(
        ok=False,
        secid=secid,
        name=name,
        as_of=as_of,
        industry=industry,
        status=CapitalReturnStatus.INSUFFICIENT_DATA,
        nopat_basis=NOPATBasis.NONE,
        ebit_ttm=None,
        ebit_reported_ttm=None,
        ebit_core_ttm=None,
        effective_tax_rate=None,
        tax_rate_source=TaxRateSource.NONE,
        nopat_ttm=None,
        invested_capital_end=None,
        invested_capital_avg=None,
        roic_ttm=None,
        roic_fy=None,
        roic_normalized=None,
        warnings=warnings,
    )


def _not_applicable_wacc(
    secid: SecID,
    name: str | None,
    as_of: Date | None,
    industry: CompanyType | None,
    risk_free: float | None,
    erp: float,
    beta: float | None,
    beta_source: BetaProvenance,
) -> WACC:
    warnings = ["financial_institution_standard_wacc_not_applicable"]
    return WACC(
        ok=False,
        secid=secid,
        name=name,
        as_of=as_of,
        industry=industry,
        status=CapitalReturnStatus.NOT_APPLICABLE,
        risk_free=parse_rounded_float(risk_free, 4),
        equity_risk_premium=erp,
        beta=parse_rounded_float(beta, 3),
        beta_source=beta_source,
        cost_of_equity=None,
        cost_of_debt=None,
        cost_of_debt_source=CostOfDebtSource.NOT_APPLICABLE,
        effective_tax_rate=None,
        market_value_equity=None,
        interest_bearing_debt=None,
        equity_weight=None,
        debt_weight=None,
        wacc=None,
        warnings=warnings,
    )


def _insufficient_wacc(
    secid: SecID,
    name: str | None,
    as_of: Date | None,
    industry: CompanyType | None,
    risk_free: float | None,
    erp: float,
    beta: float | None,
    beta_source: BetaProvenance,
    warnings: list[str],
) -> WACC:
    return WACC(
        ok=False,
        secid=secid,
        name=name,
        as_of=as_of,
        industry=industry,
        status=CapitalReturnStatus.INSUFFICIENT_DATA,
        risk_free=parse_rounded_float(risk_free, 4),
        equity_risk_premium=erp,
        beta=parse_rounded_float(beta, 3),
        beta_source=beta_source,
        cost_of_equity=None,
        cost_of_debt=None,
        cost_of_debt_source=CostOfDebtSource.NONE,
        effective_tax_rate=None,
        market_value_equity=None,
        interest_bearing_debt=None,
        equity_weight=None,
        debt_weight=None,
        wacc=None,
        warnings=warnings,
    )


def estimate_cost_of_debt(financial: FinancialReport, balance: BalanceDetail) -> float | None:
    """Estimate pre-tax cost of debt from interest expense and average debt."""
    income = financial.income[0] if financial.income else None
    if income is None:
        return None
    annual_rows = [
        row
        for row in financial.income
        if row.period is not None and row.period.quarter == 4 and row.interest_expense is not None
    ]
    income_source = annual_rows[0] if annual_rows else income
    debts = [
        row.interest_bearing_debt
        for row in balance.rows[:2]
        if row.interest_bearing_debt is not None and row.interest_bearing_debt > 0
    ]
    if income_source.interest_expense is None or not debts:
        return None
    debt_mean = float(sum(debts)) / len(debts)
    return float(income_source.interest_expense) / debt_mean
