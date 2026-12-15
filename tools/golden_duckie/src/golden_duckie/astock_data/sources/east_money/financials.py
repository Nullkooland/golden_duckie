"""Provider module."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date as Date
from typing import Any

from golden_duckie.astock_data.limits import (
    MAX_NUM_FINANCIAL_PERIODS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BalanceSheetDetailRow,
    BalanceSheetRow,
    CashflowStatementRow,
    CompanyProfile,
    EquityStructure,
    FinancialIndicatorRow,
    FinancialIndicators,
    FinancialReport,
    FinancialStatement,
    FinancialSummaryRow,
    FiscalQuarter,
    IncomeStatementRow,
    SegmentRevenue,
    SegmentRevenueRow,
    SegmentSplitType,
    StatementKind,
)
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.format import format_money
from golden_duckie.core.parse import (
    parse_float,
    parse_percent_ratio,
    parse_ratio,
    parse_rounded_float,
    parse_source_date,
    parse_str,
)
from golden_duckie.core.types import SecID

from . import transport
from .common import (
    _BALANCE_DETAIL_REPORTS,
    _REPORT_BASIC_ORGINFO,
    _REPORT_EQUITY_STRUCTURE,
    _STATEMENT_REPORT_CANDIDATES,
    REPORT_FINANCIAL,
    REPORT_FINANCIAL_INDICATORS,
    SOURCE_KEY,
    _StatementDates,
)


async def fetch_financial_report(secid: SecID, periods: int = 8) -> FinancialReport:
    """Fetch all financial data: 业绩报表 and the three statement summaries."""
    digits = secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    filter_expr = f'(SECURITY_CODE="{digits}")'

    try:
        async with asyncio.TaskGroup() as task_group:
            summary_task = task_group.create_task(
                transport._get_datacenter(
                    REPORT_FINANCIAL,
                    filter_expr=filter_expr,
                    sort=("REPORTDATE", "-1"),
                    limit=periods,
                )
            )
            statement_tasks: dict[
                StatementKind, asyncio.Task[tuple[str | None, list[dict[str, Any]]]]
            ] = {}
            for statement in (StatementKind.INCOME, StatementKind.BALANCE, StatementKind.CASHFLOW):
                statement_tasks[statement] = task_group.create_task(
                    _fetch_statement_rows(statement, filter_expr=filter_expr, limit=periods)
                )
    except* Exception as error_group:
        raise_first_exception(error_group)
    summary_rows = summary_task.result()
    statement_results = {statement: task.result() for statement, task in statement_tasks.items()}
    statement_rows = {statement: rows for statement, (_name, rows) in statement_results.items()}
    statement_names = {statement: name for statement, (name, _rows) in statement_results.items()}

    if not summary_rows and not any(statement_rows.values()):
        raise SourcePayloadError(f"no financial data for {secid!r}.")

    financial_institution = any(
        name is not None
        and name.endswith(("BINCOME", "BBALANCE", "BCASHFLOW", "IBALANCE", "IINCOME"))
        for name in statement_names.values()
    )
    summary_na = _SUMMARY_NA_FIELDS if financial_institution else ()
    balance_na = _BALANCE_NA_FIELDS if financial_institution else ()
    summary = [_build_financial_row(row, not_applicable_fields=summary_na) for row in summary_rows]
    income = [_income_row(row) for row in statement_rows[StatementKind.INCOME]]
    balance = [
        _balance_row(row, not_applicable_fields=balance_na)
        for row in statement_rows[StatementKind.BALANCE]
    ]
    cashflow = [_cashflow_row(row) for row in statement_rows[StatementKind.CASHFLOW]]
    summary = _merge_summary_with_income(summary, income, summary_na)

    first = (
        summary_rows[0]
        if summary_rows
        else next((rows[0] for rows in statement_rows.values() if rows), {})
    )
    num_rows = len(summary) + len(income) + len(balance) + len(cashflow)
    has_more = any(len(rows) >= periods for rows in (summary_rows, *(statement_rows.values())))
    return FinancialReport(
        ok=True,
        secid=secid,
        name=parse_str(first.get("SECURITY_NAME_ABBR")),
        industry=None,
        unit="CNY",
        num_rows=num_rows,
        summary=summary,
        income=income,
        balance=balance,
        cashflow=cashflow,
        has_more=has_more,
    )


def _parse_fiscal_quarter(value: object) -> FiscalQuarter | None:
    text = parse_str(value)
    if text is None or text == "":
        return None
    try:
        return FiscalQuarter.parse(text)
    except ValueError:
        return None


_SUMMARY_NA_FIELDS: tuple[str, ...] = ("gross_margin",)
_BALANCE_NA_FIELDS: tuple[str, ...] = (
    "cash",
    "current_ratio",
    "accounts_receivable",
    "inventory",
    "accounts_payable",
    "advance_receipts",
)


def _build_financial_row(
    row: dict[str, Any],
    *,
    not_applicable_fields: tuple[str, ...] = (),
) -> FinancialSummaryRow:
    revenue = parse_float(row.get("TOTAL_OPERATE_INCOME"))
    profit = parse_float(row.get("PARENT_NETPROFIT"))
    return FinancialSummaryRow(
        period=_parse_fiscal_quarter(row.get("QDATE")),
        report_date=parse_source_date(row.get("REPORTDATE")),
        notice_date=parse_source_date(row.get("NOTICE_DATE")),
        revenue=revenue,
        revenue_text=format_money(revenue),
        revenue_yoy=parse_percent_ratio(row.get("YSTZ")),
        revenue_qoq=parse_percent_ratio(row.get("YSHZ")),
        net_profit=profit,
        net_profit_text=format_money(profit),
        net_profit_yoy=parse_percent_ratio(row.get("SJLTZ")),
        net_profit_qoq=parse_percent_ratio(row.get("SJLHZ")),
        eps=parse_rounded_float(row.get("BASIC_EPS"), 4),
        bps=parse_rounded_float(row.get("BPS"), 4),
        roe=parse_percent_ratio(row.get("WEIGHTAVG_ROE")),
        gross_margin=parse_percent_ratio(row.get("XSMLL")),
        operating_cashflow_per_share=parse_rounded_float(row.get("MGJYXJJE"), 4),
        not_applicable_fields=not_applicable_fields,
    )


type _PeriodKey = tuple[FiscalQuarter | Date | None, Date | None]


def _period_key(row: FinancialSummaryRow | IncomeStatementRow) -> _PeriodKey:
    return (row.period or row.report_date, row.report_date)


def _summary_sort_key(row: FinancialSummaryRow) -> int:
    if row.report_date is not None:
        return row.report_date.toordinal()
    if row.period is not None:
        return row.period.year * 10000 + row.period.quarter * 100
    return 0


def _merge_summary_with_income(
    summary: list[FinancialSummaryRow],
    income: list[IncomeStatementRow],
    not_applicable_fields: tuple[str, ...] = (),
) -> list[FinancialSummaryRow]:
    """Fill deducted net profit from income and add income-only periods.

    The 业绩报表 endpoint (RPT_LICO_FN_CPD) does not carry deducted net profit
    and occasionally skips a period that the F10 income statement has, so the
    summary section is completed from the same-period income rows here.
    """
    income_by_key = {_period_key(row): row for row in income}
    merged: list[FinancialSummaryRow] = []
    seen: set[_PeriodKey] = set()
    for row in summary:
        key = _period_key(row)
        seen.add(key)
        source = income_by_key.get(key)
        if source is not None:
            row = replace(
                row,
                net_profit_deducted=row.net_profit_deducted
                if row.net_profit_deducted is not None
                else source.net_profit_deducted,
                net_profit_deducted_yoy=row.net_profit_deducted_yoy
                if row.net_profit_deducted_yoy is not None
                else source.net_profit_deducted_yoy,
            )
        merged.append(row)
    for key, source in income_by_key.items():
        if key in seen:
            continue
        merged.append(
            FinancialSummaryRow(
                period=source.period,
                report_date=source.report_date,
                notice_date=source.notice_date,
                revenue=source.revenue,
                revenue_text=source.revenue_text,
                revenue_yoy=source.revenue_yoy,
                revenue_qoq=None,
                net_profit=source.net_profit,
                net_profit_text=source.net_profit_text,
                net_profit_yoy=source.net_profit_yoy,
                net_profit_qoq=None,
                eps=None,
                bps=None,
                roe=None,
                gross_margin=None,
                operating_cashflow_per_share=None,
                net_profit_deducted=source.net_profit_deducted,
                net_profit_deducted_yoy=source.net_profit_deducted_yoy,
                not_applicable_fields=not_applicable_fields,
            )
        )
    merged.sort(key=_summary_sort_key, reverse=True)
    return merged


async def _fetch_statement_rows(
    statement: StatementKind,
    *,
    filter_expr: str,
    limit: int,
) -> tuple[str | None, list[dict[str, Any]]]:
    for report_name in _STATEMENT_REPORT_CANDIDATES[statement]:
        rows = await transport._get_datacenter(
            report_name,
            columns="ALL",
            filter_expr=filter_expr,
            sort=("REPORT_DATE", "-1"),
            limit=limit,
        )
        if rows:
            return report_name, rows
    return None, []


async def fetch_financial_indicators(secid: SecID, periods: int = 8) -> FinancialIndicators:
    """Fetch EastMoney F10 main indicators (ROIC, tax rate, shares, RD)."""
    digits = secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    rows = await transport._get_datacenter(
        REPORT_FINANCIAL_INDICATORS,
        columns="ALL",
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("REPORT_DATE", "-1"),
        limit=periods,
    )
    if not rows:
        raise SourcePayloadError(f"no financial indicators for {secid!r}.")
    return FinancialIndicators(
        ok=True,
        secid=secid,
        name=parse_str(rows[0].get("SECURITY_NAME_ABBR")),
        unit="CNY",
        num_rows=len(rows),
        rows=[_financial_indicator_row(row) for row in rows],
        has_more=len(rows) >= periods,
    )


_SEGMENT_SPLIT_TYPES: dict[str, SegmentSplitType] = {
    "1": SegmentSplitType.BY_PRODUCT,
    "2": SegmentSplitType.BY_INDUSTRY,
    "3": SegmentSplitType.BY_REGION,
}


async def fetch_segment_revenue(secid: SecID, periods: int = 8) -> SegmentRevenue:
    """Main-business revenue/cost/margin by product, industry and region.

    Source: EastMoney F10 ``RPT_F10_FN_MAINOP`` (主营业务构成). ``MAINOP_TYPE``
    maps to 按产品 (1), 按行业 (2) and 按地区 (3).
    """
    digits = secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    rows = await transport._get_datacenter(
        "RPT_F10_FN_MAINOP",
        columns="ALL",
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("REPORT_DATE", "-1"),
        limit=max(periods * 20, 40),
    )
    if not rows:
        raise SourcePayloadError(f"no main-business segment rows for {secid!r}.")
    report_dates: list[str] = []
    for row in rows:
        raw_date = parse_str(row.get("REPORT_DATE"))
        if raw_date is not None and raw_date != "" and raw_date not in report_dates:
            report_dates.append(raw_date)
        if len(report_dates) >= periods:
            break
    selected = set(report_dates)
    parsed: list[SegmentRevenueRow] = []
    for row in rows:
        raw_date = parse_str(row.get("REPORT_DATE"))
        if raw_date not in selected:
            continue
        revenue = parse_float(row.get("MAIN_BUSINESS_INCOME"))
        cost = parse_float(row.get("MAIN_BUSINESS_COST"))
        profit = parse_float(row.get("MAIN_BUSINESS_RPOFIT"))
        total_revenue = parse_float(row.get("TOTAL_BUSINESS_INCOME"))
        parsed.append(
            SegmentRevenueRow(
                report_date=parse_source_date(raw_date),
                report_type=parse_str(row.get("REPORT_NAME")),
                split_type=_SEGMENT_SPLIT_TYPES.get(parse_str(row.get("MAINOP_TYPE")) or ""),
                item_name=parse_str(row.get("ITEM_NAME")),
                revenue=revenue,
                revenue_text=format_money(revenue),
                revenue_ratio=parse_ratio(row.get("MBI_RATIO")),
                cost=cost,
                cost_text=format_money(cost),
                gross_profit=profit,
                gross_margin=parse_ratio(row.get("GROSS_RPOFIT_RATIO")),
                total_revenue=total_revenue,
            )
        )
    return SegmentRevenue(
        ok=True,
        secid=secid,
        name=parse_str(rows[0].get("SECURITY_NAME_ABBR")),
        unit="CNY",
        num_rows=len(parsed),
        rows=parsed,
        note=(
            "东财 F10 主营业务构成；按产品/行业/地区拆分营收、成本与毛利率。"
            "产销量通常仅在年报正文披露，本接口只提供财务金额口径。"
        ),
    )


async def fetch_balance_detail(secid: SecID, periods: int = 8) -> BalanceDetail:
    """Detailed balance-sheet items (ROIC and share-count inputs) from F10.

    General corporates use GBALANCE; banks and insurers have their own report
    layouts (BBALANCE / IBALANCE) that still carry equity, share capital and
    total assets/liabilities.
    """
    digits = secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    rows: list[dict[str, Any]] = []
    for report_name in _BALANCE_DETAIL_REPORTS:
        rows = await transport._get_datacenter(
            report_name,
            columns="ALL",
            filter_expr=f'(SECURITY_CODE="{digits}")',
            sort=("REPORT_DATE", "-1"),
            limit=periods,
        )
        if rows:
            break
    if not rows:
        raise SourcePayloadError(f"no detail balance sheet for {secid!r}.")
    return BalanceDetail(
        ok=True,
        secid=secid,
        name=parse_str(rows[0].get("SECURITY_NAME_ABBR")),
        unit="CNY",
        num_rows=len(rows),
        rows=[_balance_detail_row(row) for row in rows],
        has_more=len(rows) >= periods,
    )


def _first_float(row: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = parse_float(row.get(key))
        if value is not None:
            return value
    return None


def _first_percent_ratio(row: dict[str, Any], percent_digits: int, *keys: str) -> float | None:
    for key in keys:
        value = parse_percent_ratio(row.get(key), percent_digits + 2)
        if value is not None:
            return value
    return None


def _financial_indicator_row(row: dict[str, Any]) -> FinancialIndicatorRow:
    dates = _statement_dates(row)
    return FinancialIndicatorRow(
        period=dates.period,
        report_date=dates.report_date,
        notice_date=dates.notice_date,
        roic=parse_percent_ratio(row.get("ROIC")),
        roic_yoy=parse_percent_ratio(row.get("ROICTZ")),
        tax_rate=parse_percent_ratio(row.get("TAXRATE")),
        per_ebit=parse_rounded_float(row.get("PER_EBIT"), 4),
        rd_expend=parse_float(row.get("RDEXPEND")),
        total_share=parse_float(row.get("TOTAL_SHARE")),
        roe_weighted=parse_percent_ratio(row.get("ROEJQ")),
        gross_margin=parse_percent_ratio(row.get("XSMLL")),
        net_margin=parse_percent_ratio(row.get("XSJLL")),
        interest_coverage=parse_rounded_float(row.get("INTSTCOVRATE")),
        fcff_forward=parse_float(row.get("FCFF_FORWARD")),
        fcff_back=parse_float(row.get("FCFF_BACK")),
        net_interest_spread=parse_percent_ratio(row.get("NET_INTEREST_SPREAD")),
        net_interest_margin=parse_percent_ratio(row.get("NET_INTEREST_MARGIN")),
        non_performing_loan_ratio=parse_percent_ratio(row.get("NONPERLOAN")),
        loan_provision_ratio=parse_percent_ratio(row.get("LOAN_PROVISION_RATIO")),
        provision_coverage_ratio=parse_percent_ratio(row.get("BLDKBBL")),
        cet1_ratio=parse_percent_ratio(row.get("HXYJBCZL")),
        tier1_capital_ratio=parse_percent_ratio(row.get("FIRST_ADEQUACY_RATIO")),
        capital_adequacy_ratio=parse_percent_ratio(row.get("NEWCAPITALADER")),
        overdue_loans=parse_float(row.get("OVERDUE_LOANS")),
        non_performing_loan_balance=parse_float(row.get("NON_PERFORMING_LOAN")),
        gross_loans=parse_float(row.get("GROSSLOANS")),
        total_deposits=parse_float(row.get("TOTALDEPOSITS")),
    )


def _balance_detail_row(row: dict[str, Any]) -> BalanceSheetDetailRow:
    dates = _statement_dates(row)
    short_loan = parse_float(row.get("SHORT_LOAN"))
    short_bond = parse_float(row.get("SHORT_BOND_PAYABLE"))
    noncurrent_1y = parse_float(row.get("NONCURRENT_LIAB_1YEAR"))
    long_loan = parse_float(row.get("LONG_LOAN"))
    bond_payable = parse_float(row.get("BOND_PAYABLE"))
    lease_liab = parse_float(row.get("LEASE_LIAB"))
    cash = parse_float(row.get("MONETARYFUNDS"))
    parts = [short_loan, short_bond, noncurrent_1y, long_loan, bond_payable, lease_liab]
    present = [part for part in parts if part is not None]
    interest_bearing_debt = sum(present) if present else None
    net_debt = (
        interest_bearing_debt - cash
        if interest_bearing_debt is not None and cash is not None
        else None
    )
    return BalanceSheetDetailRow(
        period=dates.period,
        report_date=dates.report_date,
        notice_date=dates.notice_date,
        short_loan=short_loan,
        short_bond_payable=short_bond,
        noncurrent_liab_1year=noncurrent_1y,
        long_loan=long_loan,
        bond_payable=bond_payable,
        lease_liab=lease_liab,
        interest_bearing_debt=interest_bearing_debt,
        interest_bearing_debt_text=format_money(interest_bearing_debt),
        cash=cash,
        net_debt=net_debt,
        net_debt_text=format_money(net_debt),
        total_assets=parse_float(row.get("TOTAL_ASSETS")),
        total_liabilities=parse_float(row.get("TOTAL_LIABILITIES")),
        total_equity=parse_float(row.get("TOTAL_EQUITY")),
        parent_equity=parse_float(row.get("TOTAL_PARENT_EQUITY")),
        minority_equity=parse_float(row.get("MINORITY_EQUITY")),
        share_capital=parse_float(row.get("SHARE_CAPITAL")),
        treasury_shares=parse_float(row.get("TREASURY_SHARES")),
        total_current_assets=parse_float(row.get("TOTAL_CURRENT_ASSETS")),
        total_current_liab=parse_float(row.get("TOTAL_CURRENT_LIAB")),
        contract_asset=parse_float(row.get("CONTRACT_ASSET")),
        contract_liab=parse_float(row.get("CONTRACT_LIAB")),
        trade_finasset=parse_float(row.get("TRADE_FINASSET")),
        other_current_asset=parse_float(row.get("OTHER_CURRENT_ASSET")),
        other_noncurrent_finasset=parse_float(row.get("OTHER_NONCURRENT_FINASSET")),
        cip=parse_float(row.get("CIP")),
        intangible_asset=parse_float(row.get("INTANGIBLE_ASSET")),
        goodwill=parse_float(row.get("GOODWILL")),
        defer_tax_asset=parse_float(row.get("DEFER_TAX_ASSET")),
        defer_tax_liab=parse_float(row.get("DEFER_TAX_LIAB")),
        right_of_use_asset=parse_float(row.get("USERIGHT_ASSET")),
    )


async def _fetch_financial_statements(
    secid: SecID,
    statement: StatementKind = StatementKind.INCOME,
    periods: int = 8,
) -> FinancialStatement:
    digits = secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    statement = StatementKind(statement)

    _report_name, rows = await _fetch_statement_rows(
        statement,
        filter_expr=f'(SECURITY_CODE="{digits}")',
        limit=periods,
    )
    if not rows:
        raise SourcePayloadError(f"no {statement.value} statement data for {secid!r}.")

    return FinancialStatement(
        ok=True,
        secid=secid,
        name=parse_str(rows[0].get("SECURITY_NAME_ABBR")),
        statement=statement,
        unit="CNY",
        num_rows=len(rows),
        rows=[_build_statement_row(statement, row) for row in rows],
        has_more=len(rows) >= periods,
    )


def _statement_dates(row: dict[str, Any]) -> _StatementDates:
    report_date = parse_source_date(row.get("REPORT_DATE"))
    return _StatementDates(
        period=FiscalQuarter.from_source_date(report_date),
        report_date=report_date,
        notice_date=parse_source_date(row.get("NOTICE_DATE")),
    )


def _income_row(row: dict[str, Any]) -> IncomeStatementRow:
    revenue = _first_float(row, "TOTAL_OPERATE_INCOME", "OPERATE_INCOME")
    profit = parse_float(row.get("PARENT_NETPROFIT"))
    dates = _statement_dates(row)
    net_profit_total = parse_float(row.get("NETPROFIT"))
    return IncomeStatementRow(
        period=dates.period,
        report_date=dates.report_date,
        notice_date=dates.notice_date,
        revenue=revenue,
        revenue_text=format_money(revenue),
        revenue_yoy=_first_percent_ratio(
            row, 2, "TOI_RATIO", "TOTAL_OPERATE_INCOME_YOY", "OPERATE_INCOME_YOY"
        ),
        operating_cost=parse_float(row.get("OPERATE_COST")),
        operating_cost_yoy=_first_percent_ratio(
            row, 2, "OPERATE_EXPENSE_RATIO", "OPERATE_COST_YOY"
        ),
        total_operating_cost=parse_float(row.get("TOTAL_OPERATE_COST")),
        total_operating_cost_yoy=_first_percent_ratio(
            row, 2, "TOE_RATIO", "TOTAL_OPERATE_COST_YOY"
        ),
        selling_expense=parse_float(row.get("SALE_EXPENSE")),
        admin_expense=parse_float(row.get("MANAGE_EXPENSE")),
        finance_expense=parse_float(row.get("FINANCE_EXPENSE")),
        operating_profit=parse_float(row.get("OPERATE_PROFIT")),
        operating_profit_yoy=_first_percent_ratio(
            row, 2, "OPERATE_PROFIT_RATIO", "OPERATE_PROFIT_YOY"
        ),
        total_profit=parse_float(row.get("TOTAL_PROFIT")),
        income_tax=parse_float(row.get("INCOME_TAX")),
        net_profit=profit,
        net_profit_text=format_money(profit),
        net_profit_yoy=_first_percent_ratio(
            row, 2, "PARENT_NETPROFIT_RATIO", "PARENT_NETPROFIT_YOY"
        ),
        net_profit_deducted=parse_float(row.get("DEDUCT_PARENT_NETPROFIT")),
        net_profit_deducted_yoy=_first_percent_ratio(
            row, 2, "DPN_RATIO", "DEDUCT_PARENT_NETPROFIT_YOY"
        ),
        taxes_surcharges=parse_float(row.get("OPERATE_TAX_ADD")),
        research_expense=parse_float(row.get("RESEARCH_EXPENSE")),
        investment_income=parse_float(row.get("INVEST_INCOME")),
        fair_value_change_income=parse_float(row.get("FAIRVALUE_CHANGE_INCOME")),
        other_income=parse_float(row.get("OTHER_INCOME")),
        asset_disposal_income=parse_float(row.get("ASSET_DISPOSAL_INCOME")),
        credit_impairment_loss=parse_float(row.get("CREDIT_IMPAIRMENT_LOSS")),
        asset_impairment_loss=parse_float(row.get("ASSET_IMPAIRMENT_LOSS")),
        non_operating_income=parse_float(row.get("NONBUSINESS_INCOME")),
        non_operating_expense=parse_float(row.get("NONBUSINESS_EXPENSE")),
        minority_interest_income=parse_float(row.get("MINORITY_INTEREST")),
        interest_expense=_first_float(row, "FE_INTEREST_EXPENSE", "INTEREST_EXPENSE"),
        interest_income=_first_float(row, "FE_INTEREST_INCOME", "INTEREST_INCOME"),
        net_profit_total=net_profit_total if net_profit_total is not None else profit,
    )


def _balance_row(
    row: dict[str, Any],
    *,
    not_applicable_fields: tuple[str, ...] = (),
) -> BalanceSheetRow:
    assets = parse_float(row.get("TOTAL_ASSETS"))
    liabilities = parse_float(row.get("TOTAL_LIABILITIES"))
    equity = parse_float(row.get("TOTAL_EQUITY"))
    current_assets = parse_float(row.get("TOTAL_CURRENT_ASSETS"))
    current_liab = parse_float(row.get("TOTAL_CURRENT_LIAB"))
    debt_ratio = parse_percent_ratio(row.get("DEBT_ASSET_RATIO"))
    if debt_ratio is None and assets is not None and assets > 0 and liabilities is not None:
        debt_ratio = round(liabilities / assets, 4)
    current_ratio = parse_percent_ratio(row.get("CURRENT_RATIO"))
    if (
        current_ratio is None
        and current_assets is not None
        and current_liab is not None
        and current_liab > 0
    ):
        current_ratio = round(current_assets / current_liab, 4)
    dates = _statement_dates(row)
    return BalanceSheetRow(
        period=dates.period,
        report_date=dates.report_date,
        notice_date=dates.notice_date,
        total_assets=assets,
        total_assets_text=format_money(assets),
        total_assets_yoy=_first_percent_ratio(row, 2, "TOTAL_ASSETS_RATIO", "TOTAL_ASSETS_YOY"),
        total_liabilities=liabilities,
        total_liabilities_text=format_money(liabilities),
        total_liabilities_yoy=_first_percent_ratio(
            row, 2, "TOTAL_LIAB_RATIO", "TOTAL_LIABILITIES_YOY"
        ),
        total_equity=equity,
        total_equity_text=format_money(equity),
        total_equity_yoy=_first_percent_ratio(row, 2, "TOTAL_EQUITY_RATIO", "TOTAL_EQUITY_YOY"),
        debt_asset_ratio=debt_ratio,
        current_ratio=current_ratio,
        cash=parse_float(row.get("MONETARYFUNDS")),
        cash_yoy=_first_percent_ratio(row, 2, "MONETARYFUNDS_RATIO", "MONETARYFUNDS_YOY"),
        accounts_receivable=parse_float(row.get("ACCOUNTS_RECE")),
        accounts_receivable_yoy=_first_percent_ratio(
            row, 2, "ACCOUNTS_RECE_RATIO", "ACCOUNTS_RECE_YOY"
        ),
        inventory=parse_float(row.get("INVENTORY")),
        inventory_yoy=_first_percent_ratio(row, 2, "INVENTORY_RATIO", "INVENTORY_YOY"),
        fixed_assets=parse_float(row.get("FIXED_ASSET")),
        accounts_payable=parse_float(row.get("ACCOUNTS_PAYABLE")),
        accounts_payable_yoy=_first_percent_ratio(
            row, 2, "ACCOUNTS_PAYABLE_RATIO", "ACCOUNTS_PAYABLE_YOY"
        ),
        advance_receipts=parse_float(row.get("ADVANCE_RECEIVABLES")),
        total_current_assets=current_assets,
        total_current_liab=current_liab,
        contract_asset=parse_float(row.get("CONTRACT_ASSET")),
        contract_liab=parse_float(row.get("CONTRACT_LIAB")),
        trade_finasset=parse_float(row.get("TRADE_FINASSET")),
        other_current_asset=parse_float(row.get("OTHER_CURRENT_ASSET")),
        other_noncurrent_finasset=parse_float(row.get("OTHER_NONCURRENT_FINASSET")),
        cip=parse_float(row.get("CIP")),
        intangible_asset=parse_float(row.get("INTANGIBLE_ASSET")),
        goodwill=parse_float(row.get("GOODWILL")),
        defer_tax_asset=parse_float(row.get("DEFER_TAX_ASSET")),
        defer_tax_liab=parse_float(row.get("DEFER_TAX_LIAB")),
        right_of_use_asset=parse_float(row.get("USERIGHT_ASSET")),
        not_applicable_fields=not_applicable_fields,
    )


def _cashflow_row(row: dict[str, Any]) -> CashflowStatementRow:
    operating = parse_float(row.get("NETCASH_OPERATE"))
    dates = _statement_dates(row)
    return CashflowStatementRow(
        period=dates.period,
        report_date=dates.report_date,
        notice_date=dates.notice_date,
        operating_cashflow=operating,
        operating_cashflow_text=format_money(operating),
        operating_cashflow_yoy=_first_percent_ratio(
            row, 2, "NETCASH_OPERATE_RATIO", "NETCASH_OPERATE_YOY"
        ),
        investing_cashflow=parse_float(row.get("NETCASH_INVEST")),
        investing_cashflow_yoy=_first_percent_ratio(
            row, 2, "NETCASH_INVEST_RATIO", "NETCASH_INVEST_YOY"
        ),
        financing_cashflow=parse_float(row.get("NETCASH_FINANCE")),
        financing_cashflow_yoy=_first_percent_ratio(
            row, 2, "NETCASH_FINANCE_RATIO", "NETCASH_FINANCE_YOY"
        ),
        cash_change=parse_float(row.get("CCE_ADD")),
        cash_change_yoy=_first_percent_ratio(row, 2, "CCE_ADD_RATIO", "CCE_ADD_YOY"),
        cash_received_from_sales=parse_float(row.get("SALES_SERVICES")),
        cash_received_from_sales_yoy=_first_percent_ratio(
            row, 2, "SALES_SERVICES_RATIO", "SALES_SERVICES_YOY"
        ),
        staff_cash=parse_float(row.get("PAY_STAFF_CASH")),
        staff_cash_yoy=_first_percent_ratio(row, 2, "PSC_RATIO", "PAY_STAFF_CASH_YOY"),
        capital_expenditure=parse_float(row.get("CONSTRUCT_LONG_ASSET")),
        capital_expenditure_yoy=_first_percent_ratio(
            row, 2, "CLA_RATIO", "CONSTRUCT_LONG_ASSET_YOY"
        ),
        investment_income_cash=parse_float(row.get("RECEIVE_INVEST_INCOME")),
        depreciation_fixed_assets=parse_float(row.get("FA_IR_DEPR")),
        amortization_intangible=parse_float(row.get("IA_AMORTIZE")),
        amortization_right_of_use=parse_float(row.get("USERIGHT_ASSET_AMORTIZE")),
        depreciation_oil_gas=parse_float(row.get("OILGAS_BIOLOGY_DEPR")),
        amortization_long_prepaid=parse_float(row.get("LPE_AMORTIZE")),
        asset_impairment=parse_float(row.get("ASSET_IMPAIRMENT")),
        paid_taxes=parse_float(row.get("PAY_ALL_TAX")),
        paid_interest=parse_float(row.get("PAY_INTEREST_COMMISSION")),
        dividend_interest_paid=parse_float(row.get("ASSIGN_DIVIDEND_PORFIT")),
        working_capital_receivables=parse_float(row.get("OPERATE_RECE_REDUCE")),
        working_capital_payables=parse_float(row.get("OPERATE_PAYABLE_ADD")),
        inventory_reduce=parse_float(row.get("INVENTORY_REDUCE")),
    )


def _build_statement_row(
    statement: StatementKind, row: dict[str, Any]
) -> IncomeStatementRow | BalanceSheetRow | CashflowStatementRow:
    match statement:
        case StatementKind.INCOME:
            return _income_row(row)
        case StatementKind.BALANCE:
            return _balance_row(row)
        case _:
            return _cashflow_row(row)


def _parse_equity_structure(secid: SecID, row: dict[str, Any]) -> EquityStructure:
    return EquityStructure(
        ok=True,
        source=SOURCE_KEY,
        secid=secid,
        end_date=parse_source_date(row.get("END_DATE")),
        change_reason=parse_str(row.get("CHANGE_REASON")),
        total_shares=parse_float(row.get("TOTAL_SHARES")),
        total_a_shares=parse_float(row.get("TOTAL_A_SHARES")),
        listed_a_shares=parse_float(row.get("LISTED_A_SHARES")),
        h_free_shares=parse_float(row.get("H_FREE_SHARE")),
    )


async def fetch_company_profile(secid: SecID) -> CompanyProfile:
    """Latest EastMoney F10 basic profile and industry classification."""
    digits = secid.to_stock_code()
    rows = await transport._get_datacenter(
        _REPORT_BASIC_ORGINFO,
        columns="ALL",
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("SECURITY_CODE", "1"),
        limit=1,
    )
    if not rows:
        raise SourcePayloadError(f"no company profile data for {secid!r}.")
    row = rows[0]
    return CompanyProfile(
        ok=True,
        source=SOURCE_KEY,
        secid=secid,
        name=parse_str(row.get("SECURITY_NAME_ABBR")),
        em2016=parse_str(row.get("EM2016")),
        industry_csrc=parse_str(row.get("INDUSTRYCSRC1")),
        board_name_level=parse_str(row.get("BOARD_NAME_LEVEL")),
        listing_date=parse_source_date(row.get("LISTING_DATE")),
    )


async def fetch_equity_structure(secid: SecID) -> EquityStructure:
    """Latest total/A/H share structure from EastMoney F10."""
    digits = secid.to_stock_code()
    rows = await transport._get_datacenter(
        _REPORT_EQUITY_STRUCTURE,
        columns="ALL",
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("END_DATE", "-1"),
        limit=1,
    )
    if not rows:
        raise SourcePayloadError(f"no equity structure data for {secid!r}.")
    return _parse_equity_structure(secid, rows[0])


async def fetch_equity_structure_history(secid: SecID, periods: int = 40) -> list[EquityStructure]:
    """Historical F10 share-structure rows, newest first."""
    digits = secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS)
    rows = await transport._get_datacenter(
        _REPORT_EQUITY_STRUCTURE,
        columns="ALL",
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("END_DATE", "-1"),
        limit=periods,
    )
    if not rows:
        raise SourcePayloadError(f"no equity structure data for {secid!r}.")
    return [_parse_equity_structure(secid, row) for row in rows]
