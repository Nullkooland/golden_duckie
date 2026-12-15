"""Earnings-season review: data consistency, discipline checks, anomaly flags.

Pure functions over already-fetched ``FinancialReport`` data. No network
or file IO. The output is meant to be read next to the thesis card: every
number is recomputable, warnings are evidence for the tracking log, and the
report itself never changes a thesis.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date as Date
from typing import Protocol

from golden_duckie.astock_analysis.models import (
    CheckStatus,
    FinancialReview,
    FinancialReviewStatus,
    ReviewCategory,
    ReviewFinding,
)
from golden_duckie.astock_data.models import (
    BalanceSheetRow,
    CashflowStatementRow,
    CompanyType,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_money, format_percent, format_signed_percent
from golden_duckie.core.parse import get_date_cn

PASS = CheckStatus.PASS
WARN = CheckStatus.WARN
FAIL = CheckStatus.FAIL
INFO = CheckStatus.INFO
NA = CheckStatus.NA

_CONSISTENCY = ReviewCategory.CONSISTENCY
_DISCIPLINE = ReviewCategory.DISCIPLINE
_ANOMALY = ReviewCategory.ANOMALY


class _PeriodRow(Protocol):
    @property
    def period(self) -> FiscalQuarter | None: ...


def _find_period_row[T: _PeriodRow](rows: Sequence[T], period: FiscalQuarter | None) -> T | None:
    if period is None:
        return None
    for row in rows:
        if row.period == period:
            return row
    return None


def _compute_relative_difference(left: float | None, right: float | None) -> float | None:
    if left is None or right is None or left == 0:
        return None
    return abs(left - right) / abs(left)


@dataclass(frozen=True, slots=True)
class _ReviewContext:
    financial: FinancialReport
    latest_summary: FinancialSummaryRow
    summary_rows: list[FinancialSummaryRow]
    period: FiscalQuarter
    previous_summary: FinancialSummaryRow | None
    income: IncomeStatementRow | None
    balance: BalanceSheetRow | None
    cashflow: CashflowStatementRow | None
    revenue: float | None
    net_profit: float | None
    revenue_yoy: float | None
    net_profit_yoy: float | None
    deducted_net_profit: float | None
    deducted_net_profit_yoy: float | None
    gross_margin: float | None
    operating_cashflow: float | None
    operating_cashflow_yoy: float | None
    cash_received_from_sales: float | None
    capital_expenditure: float | None
    capital_expenditure_yoy: float | None
    accounts_receivable: float | None
    accounts_receivable_yoy: float | None
    inventory: float | None
    inventory_yoy: float | None
    debt_ratio: float | None
    current_ratio: float | None
    industry: CompanyType | None
    financial_institution: bool
    equity_method_like: bool


@dataclass(frozen=True, slots=True)
class _DisciplineOutcome:
    findings: list[ReviewFinding]
    operating_cashflow_to_net_profit_ratio: float | None
    non_recurring_ratio: float | None
    collection: float | None


def _add_finding(
    findings: list[ReviewFinding],
    category: ReviewCategory,
    finding_code: str,
    label: str,
    status: CheckStatus,
    detail: str,
) -> None:
    findings.append(
        ReviewFinding(
            category=category,
            finding_code=finding_code,
            label=label,
            status=status,
            detail=detail,
        )
    )


def _build_context(
    financial: FinancialReport,
    latest_summary: FinancialSummaryRow,
    summary_rows: list[FinancialSummaryRow],
) -> _ReviewContext:
    assert latest_summary.period is not None
    period = latest_summary.period
    previous_summary = _find_period_row(financial.summary, period.previous_year())
    income = _find_period_row(financial.income, period)
    balance = _find_period_row(financial.balance, period)
    cashflow = _find_period_row(financial.cashflow, period)

    # ---- convenience values ----------------------------------------------- #
    revenue = income.revenue if income and income.revenue is not None else latest_summary.revenue
    net_profit = (
        income.net_profit if income and income.net_profit is not None else latest_summary.net_profit
    )
    revenue_yoy = (
        latest_summary.revenue_yoy
        if latest_summary.revenue_yoy is not None
        else (income.revenue_yoy if income else None)
    )
    net_profit_yoy = (
        latest_summary.net_profit_yoy
        if latest_summary.net_profit_yoy is not None
        else (income.net_profit_yoy if income else None)
    )
    deducted_net_profit = income.net_profit_deducted if income else None
    deducted_net_profit_yoy = income.net_profit_deducted_yoy if income else None
    gross_margin = latest_summary.gross_margin
    operating_cashflow = cashflow.operating_cashflow if cashflow else None
    operating_cashflow_yoy = cashflow.operating_cashflow_yoy if cashflow else None
    cash_received_from_sales = cashflow.cash_received_from_sales if cashflow else None
    capital_expenditure = cashflow.capital_expenditure if cashflow else None
    capital_expenditure_yoy = cashflow.capital_expenditure_yoy if cashflow else None
    accounts_receivable = balance.accounts_receivable if balance else None
    accounts_receivable_yoy = balance.accounts_receivable_yoy if balance else None
    inventory = balance.inventory if balance else None
    inventory_yoy = balance.inventory_yoy if balance else None
    debt_ratio = balance.debt_asset_ratio if balance else None
    current_ratio = balance.current_ratio if balance else None
    industry = financial.industry
    match industry:
        case CompanyType.FINANCIAL:
            financial_institution = True
        case (
            CompanyType.CYCLICAL
            | CompanyType.TECHNOLOGY
            | CompanyType.CONSUMER
            | CompanyType.UTILITY
            | CompanyType.NEW_ENERGY
            | CompanyType.TELECOM
            | None
        ):
            financial_institution = False
    # Equity-method holding companies (net profit > revenue: investment income
    # dominates) have no meaningful operating-cash-flow ratios.
    equity_method_like = bool(
        income
        and income.revenue
        and income.revenue > 0
        and income.net_profit is not None
        and income.net_profit > income.revenue
    )

    return _ReviewContext(
        financial=financial,
        latest_summary=latest_summary,
        summary_rows=summary_rows,
        period=period,
        previous_summary=previous_summary,
        income=income,
        balance=balance,
        cashflow=cashflow,
        revenue=revenue,
        net_profit=net_profit,
        revenue_yoy=revenue_yoy,
        net_profit_yoy=net_profit_yoy,
        deducted_net_profit=deducted_net_profit,
        deducted_net_profit_yoy=deducted_net_profit_yoy,
        gross_margin=gross_margin,
        operating_cashflow=operating_cashflow,
        operating_cashflow_yoy=operating_cashflow_yoy,
        cash_received_from_sales=cash_received_from_sales,
        capital_expenditure=capital_expenditure,
        capital_expenditure_yoy=capital_expenditure_yoy,
        accounts_receivable=accounts_receivable,
        accounts_receivable_yoy=accounts_receivable_yoy,
        inventory=inventory,
        inventory_yoy=inventory_yoy,
        debt_ratio=debt_ratio,
        current_ratio=current_ratio,
        industry=industry,
        financial_institution=financial_institution,
        equity_method_like=equity_method_like,
    )


def _check_consistency(ctx: _ReviewContext) -> list[ReviewFinding]:
    findings: list[ReviewFinding] = []
    findings.extend(_check_consistency_tables(ctx))
    findings.extend(_check_consistency_yoy(ctx))
    findings.extend(_check_consistency_balance(ctx))
    findings.extend(_check_consistency_cash(ctx))
    return findings


def _check_discipline(ctx: _ReviewContext) -> _DisciplineOutcome:
    findings: list[ReviewFinding] = []
    ocf_findings, operating_cashflow_to_net_profit_ratio = _check_discipline_ocf(ctx)
    findings.extend(ocf_findings)
    nonrec_findings, non_recurring_ratio = _check_discipline_non_recurring(ctx)
    findings.extend(nonrec_findings)
    collect_findings, collection = _check_discipline_collection(ctx)
    findings.extend(collect_findings)
    findings.extend(_check_discipline_working_capital(ctx))
    return _DisciplineOutcome(
        findings=findings,
        operating_cashflow_to_net_profit_ratio=operating_cashflow_to_net_profit_ratio,
        non_recurring_ratio=non_recurring_ratio,
        collection=collection,
    )


def _check_consistency_tables(ctx: _ReviewContext) -> list[ReviewFinding]:
    financial_institution = ctx.financial_institution
    gross_margin = ctx.gross_margin
    income = ctx.income
    latest_summary = ctx.latest_summary
    findings: list[ReviewFinding] = []
    # ---- 1. data consistency (summary vs statement tables) ---------------- #
    revenue_difference = _compute_relative_difference(
        latest_summary.revenue, income.revenue if income else None
    )
    if revenue_difference is None:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_revenue_match",
            "营收：业绩报表 vs 利润表",
            NA,
            "缺可比字段",
        )
    elif revenue_difference <= 1e-3:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_revenue_match",
            "营收：业绩报表 vs 利润表",
            PASS,
            f"两表一致（偏差 {format_percent(revenue_difference)}）",
        )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_revenue_match",
            "营收：业绩报表 vs 利润表",
            FAIL,
            f"偏差 {format_percent(revenue_difference)}（"
            f"{format_money(latest_summary.revenue)} vs "
            f"{format_money(income.revenue if income else None)}），需回源核实",
        )

    net_profit_difference = _compute_relative_difference(
        latest_summary.net_profit, income.net_profit if income else None
    )
    if net_profit_difference is None:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_net_profit_match",
            "归母净利：业绩报表 vs 利润表",
            NA,
            "缺可比字段",
        )
    elif net_profit_difference <= 1e-3:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_net_profit_match",
            "归母净利：业绩报表 vs 利润表",
            PASS,
            f"两表一致（偏差 {format_percent(net_profit_difference)}）",
        )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_net_profit_match",
            "归母净利：业绩报表 vs 利润表",
            FAIL,
            f"偏差 {format_percent(net_profit_difference)}（"
            f"{format_money(latest_summary.net_profit)} vs "
            f"{format_money(income.net_profit if income else None)}），需回源核实",
        )

    if (
        income
        and income.revenue is not None
        and income.operating_cost is not None
        and income.revenue != 0
        and gross_margin is not None
    ):
        recalculated_gross_margin = (income.revenue - income.operating_cost) / income.revenue
        gross_margin_difference = abs(recalculated_gross_margin - gross_margin)
        if gross_margin_difference <= 5e-3:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_gross_margin_match",
                "毛利率：业绩报表 vs 利润表重算",
                PASS,
                f"重算 {format_percent(recalculated_gross_margin)} vs "
                f"业绩报表 {format_percent(gross_margin)}",
            )
        else:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_gross_margin_match",
                "毛利率：业绩报表 vs 利润表重算",
                FAIL,
                f"重算 {format_percent(recalculated_gross_margin)} vs "
                f"业绩报表 {format_percent(gross_margin)}"
                f"（差 {format_percent(gross_margin_difference)}）",
            )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_gross_margin_match",
            "毛利率：业绩报表 vs 利润表重算",
            NA,
            ("银行/保险/证券无毛利率口径" if financial_institution else "缺营业成本或毛利率字段"),
        )
    return findings


def _check_consistency_yoy(ctx: _ReviewContext) -> list[ReviewFinding]:
    latest_summary = ctx.latest_summary
    previous_summary = ctx.previous_summary
    findings: list[ReviewFinding] = []
    # 1.4 YoY fields vs self-computed from last year's same period
    if (
        previous_summary is not None
        and latest_summary.revenue is not None
        and latest_summary.revenue != 0
        and previous_summary.revenue is not None
        and previous_summary.revenue != 0
    ):
        calculated_revenue_yoy = (latest_summary.revenue - previous_summary.revenue) / abs(
            previous_summary.revenue
        )
        reported_revenue_yoy = latest_summary.revenue_yoy
        if reported_revenue_yoy is None:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_revenue_yoy",
                "营收同比：字段 vs 自算",
                NA,
                f"无同比字段；自算 {format_signed_percent(calculated_revenue_yoy)}",
            )
        elif abs(calculated_revenue_yoy - reported_revenue_yoy) <= 1e-2:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_revenue_yoy",
                "营收同比：字段 vs 自算",
                PASS,
                f"字段 {format_signed_percent(reported_revenue_yoy)} vs "
                f"自算 {format_signed_percent(calculated_revenue_yoy)}",
            )
        else:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_revenue_yoy",
                "营收同比：字段 vs 自算",
                FAIL,
                f"字段 {format_signed_percent(reported_revenue_yoy)} vs "
                f"自算 {format_signed_percent(calculated_revenue_yoy)}，需回源核实",
            )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_revenue_yoy",
            "营收同比：字段 vs 自算",
            NA,
            "无上年同期数据",
        )

    if (
        previous_summary is not None
        and latest_summary.net_profit is not None
        and previous_summary.net_profit is not None
        and previous_summary.net_profit != 0
    ):
        calculated_net_profit_yoy = (latest_summary.net_profit - previous_summary.net_profit) / abs(
            previous_summary.net_profit
        )
        reported_net_profit_yoy = latest_summary.net_profit_yoy
        if reported_net_profit_yoy is None:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_net_profit_yoy",
                "归母同比：字段 vs 自算",
                NA,
                f"无同比字段；自算 {format_signed_percent(calculated_net_profit_yoy)}",
            )
        elif abs(calculated_net_profit_yoy - reported_net_profit_yoy) <= 1e-2:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_net_profit_yoy",
                "归母同比：字段 vs 自算",
                PASS,
                f"字段 {format_signed_percent(reported_net_profit_yoy)} vs "
                f"自算 {format_signed_percent(calculated_net_profit_yoy)}",
            )
        else:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_net_profit_yoy",
                "归母同比：字段 vs 自算",
                FAIL,
                f"字段 {format_signed_percent(reported_net_profit_yoy)} vs "
                f"自算 {format_signed_percent(calculated_net_profit_yoy)}，需回源核实",
            )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_net_profit_yoy",
            "归母同比：字段 vs 自算",
            NA,
            "无上年同期数据",
        )
    return findings


def _check_consistency_balance(ctx: _ReviewContext) -> list[ReviewFinding]:
    balance = ctx.balance
    debt_ratio = ctx.debt_ratio
    findings: list[ReviewFinding] = []
    # 1.5 balance identity: assets == liabilities + equity
    if (
        balance is not None
        and balance.total_assets is not None
        and balance.total_assets != 0
        and balance.total_liabilities is not None
        and balance.total_equity is not None
    ):
        balance_sheet_difference = abs(
            balance.total_assets - (balance.total_liabilities + balance.total_equity)
        )
        balance_sheet_difference = balance_sheet_difference / balance.total_assets
        if balance_sheet_difference <= 5e-3:
            _add_finding(
                findings,
                _CONSISTENCY,
                "balance_identity",
                "资产负债表恒等式（资产=负债+权益）",
                PASS,
                f"偏差 {format_percent(balance_sheet_difference)}",
            )
        else:
            _add_finding(
                findings,
                _CONSISTENCY,
                "balance_identity",
                "资产负债表恒等式（资产=负债+权益）",
                FAIL,
                f"偏差 {format_percent(balance_sheet_difference)}，需回源核实",
            )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "balance_identity",
            "资产负债表恒等式（资产=负债+权益）",
            NA,
            "缺资产负债表数据",
        )

    # 1.6 debt ratio recomputation
    if (
        balance is not None
        and balance.total_assets is not None
        and balance.total_assets != 0
        and balance.total_liabilities is not None
        and debt_ratio is not None
    ):
        recalculated_debt_ratio = balance.total_liabilities / balance.total_assets
        debt_ratio_difference = abs(recalculated_debt_ratio - debt_ratio)
        if debt_ratio_difference <= 5e-3:
            _add_finding(
                findings,
                _CONSISTENCY,
                "debt_ratio_check",
                "资产负债率：重算 vs 字段",
                PASS,
                f"重算 {format_percent(recalculated_debt_ratio)} vs "
                f"字段 {format_percent(debt_ratio)}",
            )
        else:
            _add_finding(
                findings,
                _CONSISTENCY,
                "debt_ratio_check",
                "资产负债率：重算 vs 字段",
                FAIL,
                f"重算 {format_percent(recalculated_debt_ratio)} vs "
                f"字段 {format_percent(debt_ratio)}，需回源核实",
            )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "debt_ratio_check",
            "资产负债率：重算 vs 字段",
            NA,
            "缺资产负债数据",
        )
    return findings


def _check_consistency_cash(ctx: _ReviewContext) -> list[ReviewFinding]:
    cashflow = ctx.cashflow
    latest_summary = ctx.latest_summary
    findings: list[ReviewFinding] = []
    # 1.7 OCF per share vs cash-flow statement (tolerance: 5% pass / 10% warn)
    operating_cashflow_per_share = latest_summary.operating_cashflow_per_share
    if (
        operating_cashflow_per_share is not None
        and cashflow is not None
        and cashflow.operating_cashflow is not None
        and latest_summary.eps is not None
        and latest_summary.eps > 0
        and latest_summary.net_profit is not None
        and latest_summary.net_profit > 0
    ):
        shares = latest_summary.net_profit / latest_summary.eps
        calculated_operating_cashflow = operating_cashflow_per_share * shares
        reported_operating_cashflow = cashflow.operating_cashflow
        rel = (
            abs(calculated_operating_cashflow - reported_operating_cashflow)
            / abs(reported_operating_cashflow)
            if reported_operating_cashflow
            else None
        )
        if rel is None:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_operating_cashflow_per_share",
                "每股经营现金流 × 股本 vs 现金流表",
                NA,
                "经营现金流为 0",
            )
        elif rel <= 5e-2:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_operating_cashflow_per_share",
                "每股经营现金流 × 股本 vs 现金流表",
                PASS,
                f"推算 {format_money(calculated_operating_cashflow)} vs "
                f"现金流表 {format_money(reported_operating_cashflow)}"
                f"（偏差 {format_percent(rel)}）",
            )
        elif rel <= 0.10:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_operating_cashflow_per_share",
                "每股经营现金流 × 股本 vs 现金流表",
                WARN,
                f"推算 {format_money(calculated_operating_cashflow)} vs "
                f"现金流表 {format_money(reported_operating_cashflow)}"
                f"（偏差 {format_percent(rel)}）",
            )
        else:
            _add_finding(
                findings,
                _CONSISTENCY,
                "check_operating_cashflow_per_share",
                "每股经营现金流 × 股本 vs 现金流表",
                FAIL,
                f"推算 {format_money(calculated_operating_cashflow)} vs "
                f"现金流表 {format_money(reported_operating_cashflow)}"
                f"（偏差 {format_percent(rel)}），需回源核实",
            )
    else:
        _add_finding(
            findings,
            _CONSISTENCY,
            "check_operating_cashflow_per_share",
            "每股经营现金流 × 股本 vs 现金流表",
            NA,
            "EPS≤0 或缺少每股现金流数据",
        )
    return findings


def _check_discipline_ocf(ctx: _ReviewContext) -> tuple[list[ReviewFinding], float | None]:
    equity_method_like = ctx.equity_method_like
    financial_institution = ctx.financial_institution
    net_profit = ctx.net_profit
    operating_cashflow = ctx.operating_cashflow
    findings: list[ReviewFinding] = []
    operating_cashflow_to_net_profit_ratio = (
        operating_cashflow / net_profit
        if operating_cashflow is not None and net_profit is not None and net_profit > 0
        else None
    )
    if financial_institution:
        _add_finding(
            findings,
            _DISCIPLINE,
            "operating_cashflow_to_net_profit_ratio",
            "经营现金流 / 归母净利",
            NA,
            "银行/保险/证券不适用",
        )
    elif equity_method_like:
        _add_finding(
            findings,
            _DISCIPLINE,
            "operating_cashflow_to_net_profit_ratio",
            "经营现金流 / 归母净利",
            NA,
            "权益法/投资收益主导型（净利 > 营收），经营现金流指标不适用，人工复核",
        )
    elif net_profit is not None and net_profit <= 0:
        _add_finding(
            findings,
            _DISCIPLINE,
            "operating_cashflow_to_net_profit_ratio",
            "经营现金流 / 归母净利",
            NA,
            "净利 ≤ 0，比率不具可比性",
        )
    elif operating_cashflow_to_net_profit_ratio is None:
        _add_finding(
            findings,
            _DISCIPLINE,
            "operating_cashflow_to_net_profit_ratio",
            "经营现金流 / 归母净利",
            NA,
            "缺少现金流或净利数据",
        )
    elif operating_cashflow_to_net_profit_ratio >= 0.7:
        _add_finding(
            findings,
            _DISCIPLINE,
            "operating_cashflow_to_net_profit_ratio",
            "经营现金流 / 归母净利",
            PASS,
            f"{operating_cashflow_to_net_profit_ratio:.2f}（现金流 ≥ 0.7 倍净利）",
        )
    elif operating_cashflow_to_net_profit_ratio >= 0.4:
        _add_finding(
            findings,
            _DISCIPLINE,
            "operating_cashflow_to_net_profit_ratio",
            "经营现金流 / 归母净利",
            WARN,
            f"{operating_cashflow_to_net_profit_ratio:.2f}（低于 0.7，利润含金量待确认；"
            f"当期经营现金流 {format_money(operating_cashflow)} vs "
            f"净利 {format_money(net_profit)}）",
        )
    else:
        _add_finding(
            findings,
            _DISCIPLINE,
            "operating_cashflow_to_net_profit_ratio",
            "经营现金流 / 归母净利",
            FAIL,
            f"{operating_cashflow_to_net_profit_ratio:.2f}（<0.4，利润与现金流严重不匹配；"
            f"当期经营现金流 {format_money(operating_cashflow)} vs "
            f"净利 {format_money(net_profit)}）",
        )

    return findings, operating_cashflow_to_net_profit_ratio


def _check_discipline_non_recurring(
    ctx: _ReviewContext,
) -> tuple[list[ReviewFinding], float | None]:
    deducted_net_profit = ctx.deducted_net_profit
    net_profit = ctx.net_profit
    findings: list[ReviewFinding] = []
    non_recurring_ratio: float | None = None
    if deducted_net_profit is not None and net_profit is not None and net_profit != 0:
        non_recurring_ratio = (net_profit - deducted_net_profit) / net_profit
    if deducted_net_profit is None or net_profit is None:
        _add_finding(
            findings,
            _DISCIPLINE,
            "non_recurring_ratio",
            "非经常性损益占比",
            NA,
            "缺少扣非或归母净利",
        )
    elif net_profit <= 0:
        _add_finding(
            findings,
            _DISCIPLINE,
            "non_recurring_ratio",
            "非经常性损益占比",
            NA,
            "净利为负，占比不具可比性",
        )
    else:
        assert non_recurring_ratio is not None
        if non_recurring_ratio <= 0.20:
            status = PASS
            detail = (
                f"{format_percent(non_recurring_ratio, 1)}（扣非 "
                f"{format_money(deducted_net_profit)} / "
                f"归母 {format_money(net_profit)}）"
            )
        elif non_recurring_ratio <= 0.40:
            status = WARN
            detail = (
                f"{format_percent(non_recurring_ratio, 1)}（扣非 "
                f"{format_money(deducted_net_profit)} / "
                f"归母 {format_money(net_profit)}）"
            )
        else:
            status = WARN
            detail = (
                f"{format_percent(non_recurring_ratio, 1)}（>40%，利润依赖非经常项；"
                f"扣非 {format_money(deducted_net_profit)} / "
                f"归母 {format_money(net_profit)}）"
            )
        _add_finding(
            findings, _DISCIPLINE, "non_recurring_ratio", "非经常性损益占比", status, detail
        )

    return findings, non_recurring_ratio


def _check_discipline_collection(ctx: _ReviewContext) -> tuple[list[ReviewFinding], float | None]:
    cash_received_from_sales = ctx.cash_received_from_sales
    equity_method_like = ctx.equity_method_like
    financial_institution = ctx.financial_institution
    revenue = ctx.revenue
    findings: list[ReviewFinding] = []
    collection: float | None = None
    if cash_received_from_sales is not None and revenue is not None and revenue != 0:
        collection = cash_received_from_sales / revenue
    if equity_method_like:
        _add_finding(
            findings,
            _DISCIPLINE,
            "cash_collection",
            "收现比（销售收现 / 营收）",
            NA,
            "权益法/投资收益主导型（净利 > 营收），收现比不适用，人工复核",
        )
    elif cash_received_from_sales is None or revenue is None or revenue == 0:
        _add_finding(
            findings,
            _DISCIPLINE,
            "cash_collection",
            "收现比（销售收现 / 营收）",
            NA,
            "银行/保险/证券无此口径" if financial_institution else "缺少销售收现或营收",
        )
    elif collection is not None and collection >= 0.9:
        _add_finding(
            findings,
            _DISCIPLINE,
            "cash_collection",
            "收现比（销售收现 / 营收）",
            PASS,
            f"{collection:.2f}",
        )
    elif collection is not None and collection >= 0.8:
        _add_finding(
            findings,
            _DISCIPLINE,
            "cash_collection",
            "收现比（销售收现 / 营收）",
            WARN,
            f"{collection:.2f}（低于 0.9）",
        )
    else:
        _add_finding(
            findings,
            _DISCIPLINE,
            "cash_collection",
            "收现比（销售收现 / 营收）",
            WARN,
            f"{collection:.2f}（<0.8，回款偏弱；"
            f"销售收现 {format_money(cash_received_from_sales)} / "
            f"营收 {format_money(revenue)}）",
        )

    return findings, collection


def _check_discipline_working_capital(ctx: _ReviewContext) -> list[ReviewFinding]:
    accounts_receivable = ctx.accounts_receivable
    accounts_receivable_yoy = ctx.accounts_receivable_yoy
    current_ratio = ctx.current_ratio
    debt_ratio = ctx.debt_ratio
    financial_institution = ctx.financial_institution
    gross_margin = ctx.gross_margin
    inventory = ctx.inventory
    inventory_yoy = ctx.inventory_yoy
    previous_summary = ctx.previous_summary
    revenue_yoy = ctx.revenue_yoy
    findings: list[ReviewFinding] = []
    if accounts_receivable_yoy is not None and revenue_yoy is not None:
        diff = accounts_receivable_yoy - revenue_yoy
        if diff >= 0.10:
            _add_finding(
                findings,
                _DISCIPLINE,
                "accounts_receivable_vs_revenue",
                "应收增速 vs 营收增速",
                WARN,
                f"应收 {format_signed_percent(accounts_receivable_yoy, 1)} vs "
                f"营收 {format_signed_percent(revenue_yoy, 1)}"
                f"（快 {format_signed_percent(diff, 1)}；"
                f"应收 {format_money(accounts_receivable)}）",
            )
        else:
            _add_finding(
                findings,
                _DISCIPLINE,
                "accounts_receivable_vs_revenue",
                "应收增速 vs 营收增速",
                PASS,
                f"应收 {format_signed_percent(accounts_receivable_yoy, 1)} vs "
                f"营收 {format_signed_percent(revenue_yoy, 1)}",
            )
    else:
        _add_finding(
            findings,
            _DISCIPLINE,
            "accounts_receivable_vs_revenue",
            "应收增速 vs 营收增速",
            NA,
            "缺应收或营收增速",
        )

    if inventory_yoy is not None and revenue_yoy is not None:
        diff = inventory_yoy - revenue_yoy
        if diff >= 0.10:
            _add_finding(
                findings,
                _DISCIPLINE,
                "inventory_vs_revenue",
                "存货增速 vs 营收增速",
                WARN,
                f"存货 {format_signed_percent(inventory_yoy, 1)} vs "
                f"营收 {format_signed_percent(revenue_yoy, 1)}"
                f"（快 {format_signed_percent(diff, 1)}；存货 {format_money(inventory)}）",
            )
        else:
            _add_finding(
                findings,
                _DISCIPLINE,
                "inventory_vs_revenue",
                "存货增速 vs 营收增速",
                PASS,
                f"存货 {format_signed_percent(inventory_yoy, 1)} vs "
                f"营收 {format_signed_percent(revenue_yoy, 1)}",
            )
    else:
        _add_finding(
            findings,
            _DISCIPLINE,
            "inventory_vs_revenue",
            "存货增速 vs 营收增速",
            NA,
            "缺存货或营收数据",
        )

    if (
        previous_summary is not None
        and gross_margin is not None
        and previous_summary.gross_margin is not None
    ):
        gross_margin_change = gross_margin - previous_summary.gross_margin
        status = WARN if abs(gross_margin_change) >= 5e-2 else PASS
        _add_finding(
            findings,
            _DISCIPLINE,
            "gross_margin_yoy",
            "毛利率同比变化",
            status,
            f"{format_percent(previous_summary.gross_margin)} → "
            f"{format_percent(gross_margin)}"
            f"（{format_signed_percent(gross_margin_change)}）",
        )
    else:
        _add_finding(
            findings,
            _DISCIPLINE,
            "gross_margin_yoy",
            "毛利率同比变化",
            NA,
            "无上年同期或毛利率数据",
        )

    if financial_institution:
        _add_finding(
            findings,
            _DISCIPLINE,
            "leverage",
            "负债率 / 流动比率",
            NA,
            "银行/保险/证券不适用",
        )
    elif debt_ratio is not None or current_ratio is not None:
        flags: list[str] = []
        status = PASS
        if debt_ratio is not None and debt_ratio > 0.70:
            status = WARN
            flags.append(f"资产负债率 {format_percent(debt_ratio, 1)}（>70%）")
        if current_ratio is not None and current_ratio < 1.0:
            status = WARN
            flags.append(f"流动比率 {format_percent(current_ratio, 1)}（<100%）")
        _add_finding(
            findings,
            _DISCIPLINE,
            "leverage",
            "负债率 / 流动比率",
            status,
            (
                "；".join(flags)
                if flags
                else f"负债率 {format_percent(debt_ratio)}，"
                f"流动比率 {format_percent(current_ratio)}"
            ),
        )
    else:
        _add_finding(findings, _DISCIPLINE, "leverage", "负债率 / 流动比率", NA, "缺资产负债表数据")

    return findings


def _check_anomalies(ctx: _ReviewContext) -> list[ReviewFinding]:
    capital_expenditure = ctx.capital_expenditure
    capital_expenditure_yoy = ctx.capital_expenditure_yoy
    deducted_net_profit_yoy = ctx.deducted_net_profit_yoy
    net_profit_yoy = ctx.net_profit_yoy
    operating_cashflow_yoy = ctx.operating_cashflow_yoy
    revenue_yoy = ctx.revenue_yoy
    findings: list[ReviewFinding] = []
    # ---- 3. anomaly flags -------------------------------------------------- #
    if (
        net_profit_yoy is not None
        and operating_cashflow_yoy is not None
        and net_profit_yoy > 0.10
        and operating_cashflow_yoy < -0.10
    ):
        _add_finding(
            findings,
            _ANOMALY,
            "profit_up_operating_cashflow_down",
            "净利增长但经营现金流下滑",
            WARN,
            f"归母净利 {format_signed_percent(net_profit_yoy, 1)}，"
            f"经营现金流 {format_signed_percent(operating_cashflow_yoy, 1)}",
        )

    if net_profit_yoy is not None and deducted_net_profit_yoy is not None:
        divergence = net_profit_yoy - deducted_net_profit_yoy
        if divergence >= 0.20:
            _add_finding(
                findings,
                _ANOMALY,
                "deducted_net_profit_divergence",
                "归母净利与扣非净利同比背离",
                WARN,
                f"归母 {format_signed_percent(net_profit_yoy, 1)} vs "
                f"扣非 {format_signed_percent(deducted_net_profit_yoy, 1)}"
                f"（差 {format_signed_percent(divergence, 1)}）",
            )

    if (
        revenue_yoy is not None
        and net_profit_yoy is not None
        and revenue_yoy < -0.10
        and net_profit_yoy > 0.10
    ):
        _add_finding(
            findings,
            _ANOMALY,
            "revenue_down_profit_up",
            "营收下滑但净利大增",
            WARN,
            f"营收 {format_signed_percent(revenue_yoy, 1)}，"
            f"归母净利 {format_signed_percent(net_profit_yoy, 1)}（需核实非经营项）",
        )

    if capital_expenditure_yoy is not None and capital_expenditure_yoy >= 0.50:
        _add_finding(
            findings,
            _ANOMALY,
            "capital_expenditure_surge",
            "资本开支同比激增",
            INFO,
            f"资本开支 {format_money(capital_expenditure)}，"
            f"同比 {format_signed_percent(capital_expenditure_yoy, 1)}（扩张投入，关注回报）",
        )
    return findings


def _recent_trend_rows(
    ctx: _ReviewContext,
) -> list[tuple[str, float | None, float | None, float | None, float | None, float | None]]:
    financial = ctx.financial
    summary_rows = ctx.summary_rows
    # ---- 4. recent-period trend ------------------------------------------- #
    trend_rows: list[
        tuple[str, float | None, float | None, float | None, float | None, float | None]
    ] = []
    for row in summary_rows[:5]:
        assert row.period is not None
        cashflow_row = _find_period_row(financial.cashflow, row.period)
        operating_cashflow_to_net_profit_ratio_row: float | None = None
        if (
            cashflow_row is not None
            and cashflow_row.operating_cashflow is not None
            and row.net_profit is not None
            and row.net_profit > 0
        ):
            operating_cashflow_to_net_profit_ratio_row = (
                cashflow_row.operating_cashflow / row.net_profit
            )
        trend_rows.append(
            (
                row.period.label,
                row.revenue_yoy,
                row.net_profit_yoy,
                row.gross_margin,
                row.roe,
                operating_cashflow_to_net_profit_ratio_row,
            )
        )

    return trend_rows


def review_report(
    financial: FinancialReport,
    period: FiscalQuarter | None = None,
) -> FinancialReview:
    as_of = get_date_cn()
    summary_rows = [row for row in financial.summary if row.period is not None]
    summary_rows.sort(
        key=lambda row: (row.report_date or Date.min, row.period.label if row.period else ""),
        reverse=True,
    )
    if period is not None:
        latest_summary: FinancialSummaryRow | None = _find_period_row(summary_rows, period)
        if latest_summary is None:
            available = ", ".join(
                row.period.label for row in summary_rows[:12] if row.period is not None
            )
            raise InvalidInputError(f"period {period.label!r} not found; available: {available}")
    else:
        latest_summary = summary_rows[0] if summary_rows else None

    if latest_summary is None:
        return FinancialReview(
            ok=False,
            secid=financial.secid,
            status=FinancialReviewStatus.NO_DATA,
            name=financial.name,
            industry=financial.industry,
            period=None,
            report_date=None,
            notice_date=None,
            consistency_ok=False,
            findings=[
                ReviewFinding(
                    category=_CONSISTENCY,
                    finding_code="no_data",
                    label="财报数据",
                    status=NA,
                    detail="没有可用的报告期数据",
                )
            ],
            warning_finding_codes=[],
            as_of=as_of,
            card_hint="",
        )

    ctx = _build_context(financial, latest_summary, summary_rows)
    consistency_findings = _check_consistency(ctx)
    discipline = _check_discipline(ctx)
    anomaly_findings = _check_anomalies(ctx)
    findings = [*consistency_findings, *discipline.findings, *anomaly_findings]
    warning_finding_codes = [
        finding.finding_code for finding in findings if finding.status in (WARN, FAIL)
    ]
    consistency_ok = not any(
        finding.category == _CONSISTENCY and finding.status == FAIL for finding in findings
    )
    warn_items = [finding for finding in findings if finding.status in (WARN, FAIL)]
    warn_text = (
        "；".join(f"{finding.label}：{finding.detail}" for finding in warn_items[:6])
        if warn_items
        else "无重大异动"
    )
    period_label = ctx.period.label
    card_hint = f"{as_of} 财报审阅（{period_label}）：{warn_text}。"
    return FinancialReview(
        ok=True,
        secid=financial.secid,
        status=FinancialReviewStatus.OK,
        name=financial.name,
        industry=financial.industry,
        period=ctx.period,
        report_date=ctx.latest_summary.report_date,
        notice_date=ctx.latest_summary.notice_date,
        consistency_ok=consistency_ok,
        findings=findings,
        warning_finding_codes=warning_finding_codes,
        as_of=as_of,
        card_hint=card_hint,
    )
