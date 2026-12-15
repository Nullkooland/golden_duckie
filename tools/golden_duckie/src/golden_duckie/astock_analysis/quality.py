"""De-risking quality screen over financial statements (7 metrics + 3 exemptions).

Pure functions: takes already-fetched ``FinancialReport`` and
``BalanceDetail`` and returns a verdict. No network or file IO.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date as Date
from datetime import datetime as DateTime
from typing import Protocol

from golden_duckie.astock_analysis.models import (
    CheckStatus,
    QualityMetric,
    QualityScreen,
    QualityVerdict,
)
from golden_duckie.astock_data.models import (
    BalanceDetail,
    CashflowStatementRow,
    CompanyType,
    DividendHistory,
    DividendRecord,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.core.format import format_money, format_percent, format_signed_percent
from golden_duckie.core.parse import CN_TZ

PASS = CheckStatus.PASS
FAIL = CheckStatus.FAIL
EXEMPT = CheckStatus.EXEMPT
NA = CheckStatus.NA
INSUFFICIENT = CheckStatus.INSUFFICIENT


def _date_year(value: str | None) -> int | None:
    if value is None or len(value) < 4 or not value[:4].isdigit():
        return None
    return int(value[:4])


class _PeriodRow(Protocol):
    @property
    def period(self) -> FiscalQuarter | None: ...


def _annual_rows_by_year[T: _PeriodRow](rows: Sequence[T]) -> dict[int, T]:
    """First annual row for each fiscal year."""
    out: dict[int, T] = {}
    for row in rows:
        period = row.period
        if period is not None and period.is_annual and period.year not in out:
            out[period.year] = row
    return out


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _split_factor(
    dividends: DividendHistory | list[DividendRecord] | None,
    base_year: int,
    latest_year: int,
) -> tuple[float, list[str]]:
    """Cumulative bonus/transfer split factor over (base_year, latest_year].

    Only executed events (those with an ex-dividend date) count: a 10-for-8
    bonus plus 10-for-12 transfer multiplies the share count by 3, which is
    bookkeeping, not economic dilution.
    """
    if dividends is None:
        return 1.0, []
    records = dividends.records if isinstance(dividends, DividendHistory) else dividends
    factor = 1.0
    notes: list[str] = []
    for row in records:
        ex_date = row.ex_dividend_date or row.record_date
        event_year = ex_date.year if ex_date is not None else None
        if event_year is None or not (base_year < event_year <= latest_year):
            continue
        bonus = row.bonus_per_10 if row.bonus_per_10 is not None else 0.0
        transfer = row.transfer_per_10 if row.transfer_per_10 is not None else 0.0
        if bonus + transfer <= 0:
            continue
        factor *= 1.0 + (bonus + transfer) / 10.0
        notes.append(f"{event_year} 10送{bonus:g}转{transfer:g}")
    return factor, notes


def _build_metric(
    metric_code: str,
    label: str,
    value_text: str,
    threshold: str,
    status: CheckStatus,
    detail: str,
    reason_code: str = "",
) -> QualityMetric:
    return QualityMetric(
        metric_code=metric_code,
        label=label,
        value_text=value_text,
        threshold=threshold,
        status=status,
        detail=detail,
        reason_code=reason_code,
    )


@dataclass(slots=True)
class _QualityContext:
    financial: FinancialReport
    balance: BalanceDetail | None
    dividends: DividendHistory | list[DividendRecord] | None
    thin_margin_model: bool
    as_of: Date | None
    summary: dict[int, FinancialSummaryRow]
    income: dict[int, IncomeStatementRow]
    cashflow: dict[int, CashflowStatementRow]
    shares: dict[int, float | None]
    parent_equity: dict[int, float | None]
    years: list[int]
    industry: CompanyType | None
    cyclical: bool
    financial_institution: bool
    margin_rows: list[tuple[int, float]]
    context: dict[str, float | None]
    metrics: list[QualityMetric]
    equity_method_like: bool


def _build_context(
    financial: FinancialReport,
    balance: BalanceDetail | None,
    dividends: DividendHistory | list[DividendRecord] | None,
    thin_margin_model: bool,
    as_of: Date | None,
) -> _QualityContext:
    summary = _annual_rows_by_year(financial.summary)
    income = _annual_rows_by_year(financial.income)
    cashflow = _annual_rows_by_year(financial.cashflow)
    balance_rows = _annual_rows_by_year(balance.rows) if balance is not None else {}
    shares = {year: row.share_capital for year, row in balance_rows.items()}
    parent_equity = {year: row.parent_equity for year, row in balance_rows.items()}
    years = sorted(summary, reverse=True)
    industry = financial.industry
    cyclical = industry is CompanyType.CYCLICAL
    financial_institution = industry is CompanyType.FINANCIAL
    equity_method_like = False
    metrics: list[QualityMetric] = []
    context: dict[str, float | None] = {
        "latest_gross_margin": None,
        "average_roe_5y": None,
        "operating_cashflow_to_net_profit_ratio": None,
        "free_cash_flow": None,
    }

    margin_rows: list[tuple[int, float]] = []
    for year in sorted(income, reverse=True)[:5]:
        row = income[year]
        if row.revenue is None or row.net_profit is None or row.revenue == 0:
            continue
        margin_rows.append((year, row.net_profit / row.revenue))
    return _QualityContext(
        financial=financial,
        balance=balance,
        dividends=dividends,
        thin_margin_model=thin_margin_model,
        as_of=as_of,
        summary=summary,
        income=income,
        cashflow=cashflow,
        shares=shares,
        parent_equity=parent_equity,
        years=years,
        industry=industry,
        cyclical=cyclical,
        financial_institution=financial_institution,
        margin_rows=margin_rows,
        context=context,
        metrics=metrics,
        equity_method_like=equity_method_like,
    )


def _metric_roe(ctx: _QualityContext) -> QualityMetric:
    context = ctx.context
    cyclical = ctx.cyclical
    summary = ctx.summary
    years = ctx.years
    # ---- 1. ROE: 10-year average, or 5-year mid-cycle for cyclicals -------- #
    roe_window = 5 if cyclical else 10
    roe_label = "5 年中周期平均 ROE" if cyclical else "10 年平均 ROE"
    roe_values: list[float] = []
    for year in years[:roe_window]:
        roe_value = summary[year].roe
        if roe_value is not None:
            roe_values.append(roe_value)
    if len(roe_values) < 3:
        roe_metric = _build_metric(
            "roe_10y",
            roe_label,
            "数据不足",
            "< 8%",
            INSUFFICIENT,
            f"可用年报 ROE 仅 {len(roe_values)} 期（至少 3 期）",
        )
    else:
        average_roe = _mean(roe_values)
        roe_note = "周期股按近 5 年中周期口径（tags 含“周期”）" if cyclical else ""
        roe_metric = _build_metric(
            "roe_10y",
            roe_label,
            format_percent(average_roe),
            "< 8%",
            PASS if average_roe >= 8e-2 else FAIL,
            f"近 {len(roe_values)} 个年报加权平均 ROE 均值"
            f"（区间 {format_percent(min(roe_values))}–{format_percent(max(roe_values))}）"
            + (f"；{roe_note}" if roe_note else ""),
        )

    roe_last_five_years: list[float] = []
    for year in years[:5]:
        roe_value = summary[year].roe
        if roe_value is not None:
            roe_last_five_years.append(roe_value)
    if len(roe_last_five_years) >= 3:
        context["average_roe_5y"] = _mean(roe_last_five_years)
    return roe_metric


def _metric_free_cash_flow(ctx: _QualityContext) -> QualityMetric:
    cashflow = ctx.cashflow
    context = ctx.context
    # ---- 2. 5-year cumulative FCF ------------------------------------------ #
    cashflow_years = sorted(cashflow, reverse=True)[:5]
    free_cash_flow_pairs: list[tuple[int, float]] = []
    for year in cashflow_years:
        row = cashflow[year]
        if row.operating_cashflow is not None and row.capital_expenditure is not None:
            free_cash_flow_pairs.append((year, row.operating_cashflow - row.capital_expenditure))
    if len(free_cash_flow_pairs) < 3:
        free_cash_flow_metric = _build_metric(
            "free_cash_flow_5y",
            "5 年累计自由现金流",
            "数据不足",
            "< 0",
            INSUFFICIENT,
            f"经营现金流/资本开支齐全的年报仅 {len(free_cash_flow_pairs)} 期（至少 3 期）",
        )
    else:
        free_cash_flow_total = sum(value for _, value in free_cash_flow_pairs)
        context["free_cash_flow"] = free_cash_flow_total
        detail = "单年 FCF：" + "、".join(
            f"{year} {format_money(value, digits=1)}" for year, value in free_cash_flow_pairs
        )
        free_cash_flow_metric = _build_metric(
            "free_cash_flow_5y",
            "5 年累计自由现金流",
            format_money(free_cash_flow_total, digits=1),
            "< 0",
            PASS if free_cash_flow_total >= 0 else FAIL,
            detail,
        )
    return free_cash_flow_metric


def _metric_interest_coverage(ctx: _QualityContext) -> QualityMetric:
    financial_institution = ctx.financial_institution
    income = ctx.income
    # ---- 3. interest coverage ---------------------------------------------- #
    if financial_institution:
        interest_metric = _build_metric(
            "interest_coverage",
            "利息覆盖（EBIT/利息）",
            "不适用",
            "< 2 倍",
            NA,
            "金融机构（tags 含银行/保险/证券）不适用利息覆盖指标",
        )
    elif not income:
        interest_metric = _build_metric(
            "interest_coverage",
            "利息覆盖（EBIT/利息）",
            "数据不足",
            "< 2 倍",
            INSUFFICIENT,
            "无年报利润表数据",
        )
    else:
        latest_inc_year = max(income)
        inc_row = income[latest_inc_year]
        finance_expense = inc_row.finance_expense
        if finance_expense is None:
            interest_metric = _build_metric(
                "interest_coverage",
                "利息覆盖（EBIT/利息）",
                "数据不足",
                "< 2 倍",
                INSUFFICIENT,
                f"{latest_inc_year} 年报无财务费用数据",
            )
        elif finance_expense <= 0:
            interest_metric = _build_metric(
                "interest_coverage",
                "利息覆盖（EBIT/利息）",
                "净利息收入",
                "< 2 倍",
                NA,
                f"{latest_inc_year} 财务费用 {format_money(finance_expense, digits=1)}"
                "（为负，净现金，无利息压力）",
            )
        elif inc_row.total_profit is None:
            interest_metric = _build_metric(
                "interest_coverage",
                "利息覆盖（EBIT/利息）",
                "数据不足",
                "< 2 倍",
                INSUFFICIENT,
                f"{latest_inc_year} 年报无利润总额数据",
            )
        else:
            ebit = inc_row.total_profit + finance_expense
            coverage = ebit / finance_expense
            interest_metric = _build_metric(
                "interest_coverage",
                "利息覆盖（EBIT/利息）",
                f"{coverage:.2f} 倍",
                "< 2 倍",
                PASS if coverage >= 2.0 else FAIL,
                f"{latest_inc_year} EBIT≈利润总额+财务费用={format_money(ebit, digits=1)}；"
                f"财务费用={format_money(finance_expense, digits=1)}（用财务费用代理利息）",
            )
    return interest_metric


def _metric_gross_margin(ctx: _QualityContext) -> QualityMetric:
    context = ctx.context
    financial_institution = ctx.financial_institution
    summary = ctx.summary
    years = ctx.years
    # ---- 4. long-term gross margin ----------------------------------------- #
    gross_margin_rows: list[tuple[int, float]] = []
    for year in years[:5]:
        gross_margin_value = summary[year].gross_margin
        if gross_margin_value is not None:
            gross_margin_rows.append((year, gross_margin_value))
    if not gross_margin_rows:
        gross_margin_metric = _build_metric(
            "gross_margin",
            "长期毛利率",
            "不适用" if financial_institution else "数据不足",
            "< 15%",
            NA if financial_institution else INSUFFICIENT,
            "银行/保险/证券无毛利率口径" if financial_institution else "年报无毛利率数据",
        )
    elif len(gross_margin_rows) < 3:
        gross_margin_metric = _build_metric(
            "gross_margin",
            "长期毛利率",
            "数据不足",
            "< 15%",
            INSUFFICIENT,
            f"可用毛利率年报仅 {len(gross_margin_rows)} 期（至少 3 期）",
        )
    else:
        gross_margin_average = _mean([value for _, value in gross_margin_rows])
        context["latest_gross_margin"] = summary[years[0]].gross_margin
        gross_margin_metric = _build_metric(
            "gross_margin",
            "长期毛利率",
            format_percent(gross_margin_average),
            "< 15%",
            PASS if gross_margin_average >= 0.15 else FAIL,
            "近 "
            + str(len(gross_margin_rows))
            + " 个年报均值（区间 "
            + f"{format_percent(min(value for _, value in gross_margin_rows))}–"
            + f"{format_percent(max(value for _, value in gross_margin_rows))}）",
        )
    return gross_margin_metric


def _metric_ocf_to_profit(ctx: _QualityContext) -> QualityMetric:
    cashflow = ctx.cashflow
    context = ctx.context
    income = ctx.income
    # ---- 5. OCF / net profit ratio ----------------------------------------- #
    common_years = sorted(set(cashflow) & set(income), reverse=True)[:5]
    operating_cashflow_total = 0.0
    net_profit_total = 0.0
    paired_years = 0
    for year in common_years:
        operating_cashflow = cashflow[year].operating_cashflow
        net_profit = income[year].net_profit
        if operating_cashflow is None or net_profit is None:
            continue
        operating_cashflow_total += operating_cashflow
        net_profit_total += net_profit
        paired_years += 1
    if paired_years < 3:
        operating_cashflow_metric = _build_metric(
            "operating_cashflow_to_net_profit",
            "经营现金流/净利润（5 年均值）",
            "数据不足",
            "< 0.7",
            INSUFFICIENT,
            f"现金流与净利配对年报仅 {paired_years} 期（至少 3 期）",
        )
    elif net_profit_total <= 0:
        operating_cashflow_metric = _build_metric(
            "operating_cashflow_to_net_profit",
            "经营现金流/净利润（5 年均值）",
            "净利 ≤ 0",
            "< 0.7",
            FAIL,
            f"近 {paired_years} 年合计净利 {format_money(net_profit_total, digits=1)}，"
            f"经营现金流 {format_money(operating_cashflow_total, digits=1)}",
        )
    else:
        ratio = operating_cashflow_total / net_profit_total
        context["operating_cashflow_to_net_profit_ratio"] = ratio
        operating_cashflow_metric = _build_metric(
            "operating_cashflow_to_net_profit",
            "经营现金流/净利润（5 年均值）",
            f"{ratio:.2f}",
            "< 0.7",
            PASS if ratio >= 0.7 else FAIL,
            f"近 {paired_years} 年合计经营现金流 "
            f"{format_money(operating_cashflow_total, digits=1)} ÷ "
            f"合计净利 {format_money(net_profit_total, digits=1)}",
        )
    return operating_cashflow_metric


def _metric_net_margin(ctx: _QualityContext) -> QualityMetric:
    margin_rows = ctx.margin_rows
    if len(margin_rows) < 3:
        net_margin_metric = _build_metric(
            "net_margin",
            "长期净利率",
            "数据不足",
            "< 5%",
            INSUFFICIENT,
            f"可用净利率年报仅 {len(margin_rows)} 期（至少 3 期）",
        )
    else:
        average_net_margin = _mean([value for _, value in margin_rows])
        net_margin_metric = _build_metric(
            "net_margin",
            "长期净利率",
            format_percent(average_net_margin),
            "< 5%",
            PASS if average_net_margin >= 5e-2 else FAIL,
            f"近 {len(margin_rows)} 个年报均值"
            f"（区间 {format_percent(min(value for _, value in margin_rows))}–"
            f"{format_percent(max(value for _, value in margin_rows))}）",
        )
    return net_margin_metric


def _metric_share_dilution(ctx: _QualityContext) -> QualityMetric:
    dividends = ctx.dividends
    parent_equity = ctx.parent_equity
    shares = ctx.shares
    summary = ctx.summary
    # ---- 7. 5-year share dilution ------------------------------------------ #
    share_years = sorted((year for year in shares if shares[year] is not None), reverse=True)
    if not share_years:
        share_dilution_metric = _build_metric(
            "share_dilution",
            "5 年股本膨胀",
            "数据不足",
            "> 20%",
            INSUFFICIENT,
            "无股本数据（详细资产负债表缺失）",
        )
    else:
        latest_year = share_years[0]
        latest_share = shares[latest_year]
        base_candidates = [year for year in share_years if year <= latest_year - 5]
        note = ""
        if base_candidates:
            base_year = max(base_candidates)
        elif len(share_years) >= 2:
            base_year = min(share_years)
            note = f"（仅 {latest_year - base_year} 年数据）"
        else:
            base_year = None
            note = ""
        if base_year is None or latest_share is None or shares[base_year] in (None, 0):
            share_dilution_metric = _build_metric(
                "share_dilution",
                "5 年股本膨胀",
                "数据不足",
                "> 20%",
                INSUFFICIENT,
                "股本历史不足 2 期",
            )
        else:
            base_share = shares[base_year]
            assert base_share is not None
            factor, split_notes = _split_factor(dividends, base_year, latest_year)
            raw_growth = latest_share / base_share - 1
            growth = (latest_share / base_share) / factor - 1
            # Cross-check with equity/BPS implied share count: the book
            # "share capital" account can shift with par-value or filing quirks.
            alt_growth: float | None = None
            base_bps = summary[base_year].bps if base_year in summary else None
            latest_bps = summary[latest_year].bps if latest_year in summary else None
            base_eq = parent_equity.get(base_year)
            latest_eq = parent_equity.get(latest_year)
            if (
                base_bps is not None
                and base_bps != 0
                and latest_bps is not None
                and latest_bps != 0
                and base_eq is not None
                and base_eq > 0
                and latest_eq is not None
                and latest_eq > 0
            ):
                alt_raw = (latest_eq / latest_bps) / (base_eq / base_bps)
                alt_growth = alt_raw / factor - 1
            split_text = ""
            if split_notes:
                split_text = (
                    f"；期间送转/转增 {'、'.join(split_notes)}，累计 ×{factor:.2f}"
                    f"（原账面 {format_signed_percent(raw_growth, 1)}）"
                )
            if growth > 0.20 and (alt_growth is None or alt_growth > 0.20):
                status = FAIL
                caveat = ""
            elif alt_growth is not None and (
                (growth > 0.20 and alt_growth <= 0.20) or (alt_growth > 0.20 and growth <= 0.20)
            ):
                status = INSUFFICIENT
                caveat = (
                    "；账面股本与 BPS 反推口径不一致"
                    f"（账面 {format_signed_percent(growth, 1)} vs "
                    f"BPS 反推 {format_signed_percent(alt_growth, 1)}），需人工复核"
                )
            else:
                status = PASS
                caveat = ""
            detail = (
                f"{base_year} 股本 {base_share:.4g} → {latest_year} {latest_share:.4g}"
                f"{split_text}{note}{caveat}"
            )
            if alt_growth is not None and status == PASS:
                detail += f"；BPS 反推 {format_signed_percent(alt_growth, 1)}"
            share_dilution_metric = _build_metric(
                "share_dilution",
                "5 年股本膨胀",
                format_signed_percent(growth, 1),
                "> 20%",
                status,
                detail,
            )
    return share_dilution_metric


def _detect_equity_method_like(ctx: _QualityContext) -> bool:
    income = ctx.income
    # ---- equity-method / holding-company detection ------------------------- #
    # A company whose net profit exceeds revenue is mostly investment income
    # (equity-method stakes), so operating cash-flow ratios do not apply.
    equity_method_like = False
    if income:
        latest_income = income[max(income)]
        if (
            latest_income.revenue is not None
            and latest_income.net_profit is not None
            and latest_income.revenue > 0
            and latest_income.net_profit > latest_income.revenue
        ):
            equity_method_like = True

    return equity_method_like


def _apply_exemptions(ctx: _QualityContext) -> list[QualityMetric]:
    cashflow = ctx.cashflow
    metrics = ctx.metrics
    context = ctx.context
    equity_method_like = ctx.equity_method_like
    margin_rows = ctx.margin_rows
    thin_margin_model = ctx.thin_margin_model
    years = ctx.years
    # ---- exemptions A / B / C ---------------------------------------------- #
    latest_gross_margin = context["latest_gross_margin"]
    average_roe_5y = context["average_roe_5y"]

    operating_cashflow_last_two: list[float] = []
    for year in sorted(cashflow, reverse=True)[:2]:
        operating_cashflow_value = cashflow[year].operating_cashflow
        if operating_cashflow_value is not None:
            operating_cashflow_last_two.append(operating_cashflow_value)
    exemption_a_eligible = (
        len(years) < 10
        and latest_gross_margin is not None
        and latest_gross_margin > 0.30
        and len(operating_cashflow_last_two) == 2
        and operating_cashflow_last_two[0] > 0
        and operating_cashflow_last_two[1] > 0
        and len(years) >= 2
    )

    recent_margins = [
        value for _, value in sorted(margin_rows, key=lambda x: x[0], reverse=True)[:3]
    ]
    net_margin_rising = (
        len(recent_margins) >= 3 and recent_margins[0] > recent_margins[1] > recent_margins[2]
    )
    net_margin_recovered = (
        len(recent_margins) >= 2 and (recent_margins[0] + recent_margins[1]) / 2 >= 5e-2
    )
    exemption_b_eligible = (
        latest_gross_margin is not None
        and latest_gross_margin > 0.30
        and (net_margin_recovered or net_margin_rising)
    )

    operating_cashflow_to_net_profit_ratio = context["operating_cashflow_to_net_profit_ratio"]
    exemption_c_numeric = (
        average_roe_5y is not None
        and average_roe_5y > 0.12
        and operating_cashflow_to_net_profit_ratio is not None
        and operating_cashflow_to_net_profit_ratio > 1.0
    )

    updated: list[QualityMetric] = []
    for metric in metrics:
        if (
            metric.metric_code in ("free_cash_flow_5y", "operating_cashflow_to_net_profit")
            and metric.status == FAIL
            and equity_method_like
        ):
            metric = replace(
                metric,
                status=INSUFFICIENT,
                detail=metric.detail
                + "；疑似权益法/投资收益主导型（净利 > 营收），经营现金流指标不适用，人工复核",
            )
        if metric.metric_code == "roe_10y" and metric.status == FAIL and exemption_a_eligible:
            metric = replace(
                metric,
                status=EXEMPT,
                detail=metric.detail + "；豁免A（上市不足10年+毛利率>30%+近2年经营现金流>0）",
            )
        if metric.metric_code in ("gross_margin", "net_margin") and metric.status == FAIL:
            if metric.metric_code == "net_margin" and exemption_b_eligible:
                metric = replace(
                    metric,
                    status=EXEMPT,
                    detail=metric.detail + "；豁免B（毛利率>30%+近2年净利率回升≥5%）",
                )
            elif exemption_c_numeric and thin_margin_model:
                metric = replace(
                    metric,
                    status=EXEMPT,
                    detail=metric.detail + "；豁免C（近5年均ROE>12%+OCF/NI>1.0+高周转薄利模式）",
                )
            elif exemption_c_numeric and not thin_margin_model:
                metric = replace(
                    metric,
                    detail=metric.detail
                    + "；数值满足豁免C，如商业模式为会员制/平台/高周转薄利，"
                    + "传 thin_margin_model=true 复核",
                )
        updated.append(metric)
    return updated


_EXEMPT_REASON_CODES: tuple[tuple[str, str], ...] = (
    ("豁免A", "exempt_rule_a_low_base_strong_cashflow"),
    ("豁免B", "exempt_rule_b_margin_recovery"),
    ("豁免C", "exempt_rule_c_high_roe_thin_margin"),
)
_BANK_CASHFLOW_METRICS: frozenset[str] = frozenset(
    {"free_cash_flow_5y", "operating_cashflow_to_net_profit"}
)


def _annotate_quality_metrics(
    metrics: list[QualityMetric],
    *,
    industry: CompanyType | None,
    equity_method_like: bool,
) -> tuple[list[QualityMetric], list[str], list[str]]:
    """Attach structured reason codes and list metrics needing manual review."""
    annotated: list[QualityMetric] = []
    manual_review: list[str] = []
    resolution_codes: list[str] = []
    financial_institution = industry is CompanyType.FINANCIAL
    for metric in metrics:
        reason_code: str = metric.reason_code
        policy_reason: str = ""
        if metric.metric_code in _BANK_CASHFLOW_METRICS and financial_institution:
            policy_reason = "financial_institution_cashflow_not_applicable"
        elif metric.metric_code in _BANK_CASHFLOW_METRICS and equity_method_like:
            policy_reason = "equity_method_like_cashflow_not_applicable"
        if policy_reason != "":
            reason_code = policy_reason
            manual_review.append(metric.metric_code)
        elif metric.status is FAIL:
            if metric.metric_code == "share_dilution":
                reason_code = "true_share_dilution"
            else:
                reason_code = "metric_threshold_breach"
        elif metric.status is EXEMPT:
            reason_code = next(
                (code for marker, code in _EXEMPT_REASON_CODES if marker in metric.detail),
                "exempt_rule",
            )
        elif metric.status is INSUFFICIENT:
            reason_code = metric.reason_code or "insufficient_history"
            if metric.metric_code == "share_dilution" and "人工复核" in metric.detail:
                reason_code = "share_dilution_method_mismatch"
                manual_review.append(metric.metric_code)
            else:
                manual_review.append(metric.metric_code)
        elif metric.status is PASS:
            if metric.metric_code == "share_dilution" and "送转" in metric.detail:
                reason_code = "share_split_adjusted_pass"
            else:
                reason_code = "pass"
        if reason_code != "":
            resolution_codes.append(f"{metric.metric_code}:{reason_code}")
        annotated.append(replace(metric, reason_code=reason_code))
    # Deduplicate manual-review codes while preserving metric order.
    ordered = list(dict.fromkeys(manual_review))
    return annotated, ordered, list(dict.fromkeys(resolution_codes))


def screen_stock(
    financial: FinancialReport,
    balance: BalanceDetail | None = None,
    *,
    dividends: DividendHistory | list[DividendRecord] | None = None,
    thin_margin_model: bool = False,
    as_of: Date | None = None,
) -> QualityScreen:
    """Run the 7 elimination metrics plus the 3 exemption rules."""
    ctx = _build_context(financial, balance, dividends, thin_margin_model, as_of)
    ctx.metrics = [
        _metric_roe(ctx),
        _metric_free_cash_flow(ctx),
        _metric_interest_coverage(ctx),
        _metric_gross_margin(ctx),
        _metric_ocf_to_profit(ctx),
        _metric_net_margin(ctx),
        _metric_share_dilution(ctx),
    ]
    ctx.equity_method_like = _detect_equity_method_like(ctx)
    metrics = _apply_exemptions(ctx)
    metrics, manual_review, resolution_codes = _annotate_quality_metrics(
        metrics, industry=ctx.industry, equity_method_like=ctx.equity_method_like
    )
    failed = [metric.metric_code for metric in metrics if metric.status == FAIL]
    exempted = [metric.metric_code for metric in metrics if metric.status == EXEMPT]
    insufficient = [metric.metric_code for metric in metrics if metric.status == INSUFFICIENT]
    if failed:
        verdict = QualityVerdict.EXCLUDE
    elif exempted:
        verdict = QualityVerdict.EXEMPT_PASS
    else:
        verdict = QualityVerdict.PASS
    return QualityScreen(
        ok=True,
        secid=financial.secid,
        name=financial.name,
        industry=ctx.industry,
        as_of=as_of or DateTime.now(CN_TZ).date(),
        verdict=verdict,
        failed_metric_codes=failed,
        exempted_metric_codes=exempted,
        insufficient_metric_codes=insufficient,
        metrics=metrics,
        years=list(ctx.years),
        manual_review_metric_codes=manual_review,
        resolution_codes=resolution_codes,
    )
