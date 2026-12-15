"""Provider module."""

from __future__ import annotations

import asyncio
import json
from datetime import date as Date
from urllib.parse import urlencode

from golden_duckie.astock_data.limits import MAX_NUM_FINANCIAL_PERIODS, check_limit
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BalanceSheetDetailRow,
    BalanceSheetRow,
    CashflowStatementRow,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError
from golden_duckie.core.format import format_money
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import parse_float, parse_ratio
from golden_duckie.core.types import SecID

from .common import (
    _SINA_FINANCE_BALANCE,
    _SINA_FINANCE_CASHFLOW,
    _SINA_FINANCE_HOST,
    _SINA_FINANCE_INCOME,
    _SINA_FINANCE_PATH,
    _SINA_REFERER,
    SOURCE_KEY,
)
from .quotes import format_secid_symbol


async def _fetch_sina_statement(
    secid: SecID, source_type: str, periods: int
) -> list[tuple[Date, dict[str, float], dict[str, float]]]:
    """Fetch one Sina financial statement, newest report period first."""
    symbol = format_secid_symbol(secid)
    if symbol is None:
        raise InvalidInputError(f"Sina financial statements do not support {secid}.")
    query = urlencode(
        {
            "paperCode": symbol,
            "source": source_type,
            "type": "0",
            "page": "1",
            "num": str(periods),
        }
    )
    text = await get_text(
        f"{_SINA_FINANCE_HOST}/{_SINA_FINANCE_PATH}?{query}",
        referer=_SINA_REFERER,
    )
    try:
        body = json.loads(text)
    except ValueError as exc:
        raise SourcePayloadError(
            f"Sina returned invalid financial statement JSON for {secid}."
        ) from exc
    result = body.get("result") if isinstance(body, dict) else None
    data = result.get("data") if isinstance(result, dict) else None
    report_list = data.get("report_list") if isinstance(data, dict) else None
    if not isinstance(report_list, dict) or not report_list:
        raise SourcePayloadError(f"no Sina financial statement data for {secid} ({source_type}).")
    keys = sorted((str(key) for key in report_list), reverse=True)[:periods]
    rows: list[tuple[Date, dict[str, float], dict[str, float]]] = []
    for key in keys:
        obj = report_list.get(key)
        if not isinstance(obj, dict):
            continue
        compact = key.strip()
        if len(compact) != 8 or not compact.isdigit():
            continue
        try:
            period_date = Date.fromisoformat(f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}")
        except ValueError:
            continue
        values: dict[str, float] = {}
        yoy: dict[str, float] = {}
        for item in obj.get("data") or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("item_title") or "").strip()
            if not title:
                continue
            value = parse_float(item.get("item_value"))
            if value is not None:
                values[title] = value
            ratio = parse_float(item.get("item_tongbi"))
            if ratio is not None:
                yoy[title] = ratio
        rows.append((period_date, values, yoy))
    if not rows:
        raise SourcePayloadError(
            f"no usable Sina financial statement rows for {secid} ({source_type})."
        )
    return rows


def _sina_value(values: dict[str, float], *titles: str) -> float | None:
    for title in titles:
        if title in values:
            return values[title]
    return None


def _sina_yoy(yoy: dict[str, float], *titles: str) -> float | None:
    for title in titles:
        if title in yoy:
            return parse_ratio(yoy[title])
    return None


def _sina_income_row(
    period_date: Date, values: dict[str, float], yoy: dict[str, float]
) -> IncomeStatementRow:
    revenue = _sina_value(values, "营业总收入", "营业收入")
    net_profit = _sina_value(
        values,
        "归属于母公司所有者的净利润",
        "归属于母公司股东的净利润",
        "净利润",
    )
    return IncomeStatementRow(
        period=FiscalQuarter.from_source_date(period_date),
        report_date=period_date,
        notice_date=None,
        revenue=revenue,
        revenue_text=format_money(revenue),
        revenue_yoy=_sina_yoy(yoy, "营业总收入", "营业收入"),
        operating_cost=_sina_value(values, "营业成本"),
        operating_cost_yoy=_sina_yoy(yoy, "营业成本"),
        total_operating_cost=_sina_value(values, "营业总成本"),
        total_operating_cost_yoy=_sina_yoy(yoy, "营业总成本"),
        selling_expense=_sina_value(values, "销售费用"),
        admin_expense=_sina_value(values, "管理费用"),
        finance_expense=_sina_value(values, "财务费用"),
        operating_profit=_sina_value(values, "营业利润"),
        operating_profit_yoy=_sina_yoy(yoy, "营业利润"),
        total_profit=_sina_value(values, "利润总额"),
        income_tax=_sina_value(values, "所得税费用", "所得税"),
        net_profit=net_profit,
        net_profit_text=format_money(net_profit),
        net_profit_yoy=_sina_yoy(
            yoy, "归属于母公司所有者的净利润", "归属于母公司股东的净利润", "净利润"
        ),
        net_profit_deducted=None,
        net_profit_deducted_yoy=None,
        taxes_surcharges=_sina_value(values, "营业税金及附加", "税金及附加"),
        research_expense=_sina_value(values, "研发费用"),
        investment_income=_sina_value(values, "投资收益"),
        fair_value_change_income=_sina_value(values, "公允价值变动收益"),
        other_income=_sina_value(values, "其他收益"),
        asset_disposal_income=_sina_value(values, "资产处置收益"),
        credit_impairment_loss=_sina_value(values, "信用减值损失"),
        asset_impairment_loss=_sina_value(values, "资产减值损失"),
        non_operating_income=_sina_value(values, "营业外收入"),
        non_operating_expense=_sina_value(values, "营业外支出"),
        minority_interest_income=_sina_value(values, "少数股东损益"),
        interest_expense=_sina_value(values, "利息费用"),
        interest_income=_sina_value(values, "利息收入"),
        net_profit_total=_sina_value(values, "净利润", "持续经营净利润"),
    )


def _sina_balance_row(
    period_date: Date, values: dict[str, float], yoy: dict[str, float]
) -> BalanceSheetRow:
    total_assets = _sina_value(values, "资产总计")
    total_liabilities = _sina_value(values, "负债合计")
    total_equity = _sina_value(
        values, "所有者权益(或股东权益)合计", "所有者权益合计", "股东权益合计"
    )
    cash = _sina_value(values, "货币资金")
    return BalanceSheetRow(
        period=FiscalQuarter.from_source_date(period_date),
        report_date=period_date,
        notice_date=None,
        total_assets=total_assets,
        total_assets_text=format_money(total_assets),
        total_assets_yoy=_sina_yoy(yoy, "资产总计"),
        total_liabilities=total_liabilities,
        total_liabilities_text=format_money(total_liabilities),
        total_liabilities_yoy=_sina_yoy(yoy, "负债合计"),
        total_equity=total_equity,
        total_equity_text=format_money(total_equity),
        total_equity_yoy=_sina_yoy(
            yoy, "所有者权益(或股东权益)合计", "所有者权益合计", "股东权益合计"
        ),
        debt_asset_ratio=None,
        current_ratio=None,
        cash=cash,
        cash_yoy=_sina_yoy(yoy, "货币资金"),
        accounts_receivable=_sina_value(values, "应收账款", "应收票据及应收账款"),
        accounts_receivable_yoy=_sina_yoy(yoy, "应收账款", "应收票据及应收账款"),
        inventory=_sina_value(values, "存货"),
        inventory_yoy=_sina_yoy(yoy, "存货"),
        fixed_assets=_sina_value(values, "固定资产及清理合计", "固定资产净额", "固定资产净值"),
        accounts_payable=_sina_value(values, "应付账款", "应付票据及应付账款"),
        accounts_payable_yoy=_sina_yoy(yoy, "应付账款", "应付票据及应付账款"),
        advance_receipts=_sina_value(values, "预收款项"),
        total_current_assets=_sina_value(values, "流动资产合计"),
        total_current_liab=_sina_value(values, "流动负债合计"),
        contract_asset=_sina_value(values, "合同资产"),
        contract_liab=_sina_value(values, "合同负债"),
        trade_finasset=_sina_value(values, "交易性金融资产"),
        other_current_asset=_sina_value(values, "其他流动资产"),
        other_noncurrent_finasset=_sina_value(
            values, "其他非流动金融资产", "债权投资", "其他债权投资"
        ),
        cip=_sina_value(values, "在建工程合计", "在建工程"),
        intangible_asset=_sina_value(values, "无形资产"),
        goodwill=_sina_value(values, "商誉"),
        defer_tax_asset=_sina_value(values, "递延所得税资产"),
        defer_tax_liab=_sina_value(values, "递延所得税负债"),
        right_of_use_asset=_sina_value(values, "使用权资产"),
    )


def _sina_cashflow_row(
    period_date: Date, values: dict[str, float], yoy: dict[str, float]
) -> CashflowStatementRow:
    operating = _sina_value(values, "经营活动产生的现金流量净额")
    return CashflowStatementRow(
        period=FiscalQuarter.from_source_date(period_date),
        report_date=period_date,
        notice_date=None,
        operating_cashflow=operating,
        operating_cashflow_text=format_money(operating),
        operating_cashflow_yoy=_sina_yoy(yoy, "经营活动产生的现金流量净额"),
        investing_cashflow=_sina_value(values, "投资活动产生的现金流量净额"),
        investing_cashflow_yoy=_sina_yoy(yoy, "投资活动产生的现金流量净额"),
        financing_cashflow=_sina_value(values, "筹资活动产生的现金流量净额"),
        financing_cashflow_yoy=_sina_yoy(yoy, "筹资活动产生的现金流量净额"),
        cash_change=_sina_value(values, "现金及现金等价物净增加额"),
        cash_change_yoy=_sina_yoy(yoy, "现金及现金等价物净增加额"),
        cash_received_from_sales=_sina_value(values, "销售商品、提供劳务收到的现金"),
        cash_received_from_sales_yoy=_sina_yoy(yoy, "销售商品、提供劳务收到的现金"),
        staff_cash=_sina_value(values, "支付给职工以及为职工支付的现金"),
        staff_cash_yoy=_sina_yoy(yoy, "支付给职工以及为职工支付的现金"),
        capital_expenditure=_sina_value(values, "购建固定资产、无形资产和其他长期资产所支付的现金"),
        capital_expenditure_yoy=_sina_yoy(yoy, "购建固定资产、无形资产和其他长期资产所支付的现金"),
        investment_income_cash=_sina_value(values, "取得投资收益收到的现金"),
        depreciation_fixed_assets=None,
        amortization_intangible=None,
        amortization_right_of_use=None,
        depreciation_oil_gas=None,
        amortization_long_prepaid=None,
        asset_impairment=None,
        paid_taxes=_sina_value(values, "支付的各项税费"),
        paid_interest=None,
        dividend_interest_paid=_sina_value(values, "分配股利、利润或偿付利息所支付的现金"),
        working_capital_receivables=None,
        working_capital_payables=None,
        inventory_reduce=None,
    )


def _sina_summary_row(
    period_date: Date, values: dict[str, float], yoy: dict[str, float]
) -> FinancialSummaryRow:
    revenue = _sina_value(values, "营业总收入", "营业收入")
    net_profit = _sina_value(
        values, "归属于母公司所有者的净利润", "归属于母公司股东的净利润", "净利润"
    )
    eps = _sina_value(values, "基本每股收益", "稀释每股收益")
    return FinancialSummaryRow(
        period=FiscalQuarter.from_source_date(period_date),
        report_date=period_date,
        notice_date=None,
        revenue=revenue,
        revenue_text=format_money(revenue),
        revenue_yoy=_sina_yoy(yoy, "营业总收入", "营业收入"),
        revenue_qoq=None,
        net_profit=net_profit,
        net_profit_text=format_money(net_profit),
        net_profit_yoy=_sina_yoy(
            yoy, "归属于母公司所有者的净利润", "归属于母公司股东的净利润", "净利润"
        ),
        net_profit_qoq=None,
        eps=eps,
        bps=None,
        roe=None,
        gross_margin=None,
        operating_cashflow_per_share=None,
    )


def _sina_balance_detail_row(period_date: Date, values: dict[str, float]) -> BalanceSheetDetailRow:
    short_loan = _sina_value(values, "短期借款")
    short_bond = _sina_value(values, "应付短期债券")
    noncurrent_1y = _sina_value(values, "一年内到期的非流动负债")
    long_loan = _sina_value(values, "长期借款")
    bond_payable = _sina_value(values, "应付债券")
    lease_liab = _sina_value(values, "租赁负债")
    cash = _sina_value(values, "货币资金")
    present = [
        part
        for part in (short_loan, short_bond, noncurrent_1y, long_loan, bond_payable, lease_liab)
        if part is not None
    ]
    interest_bearing_debt = sum(present) if present else None
    net_debt = (
        interest_bearing_debt - cash
        if interest_bearing_debt is not None and cash is not None
        else None
    )
    total_assets = _sina_value(values, "资产总计")
    total_liabilities = _sina_value(values, "负债合计")
    total_equity = _sina_value(
        values, "所有者权益(或股东权益)合计", "所有者权益合计", "股东权益合计"
    )
    parent_equity = _sina_value(values, "归属于母公司股东权益合计", "归属于母公司所有者权益合计")
    minority_equity = _sina_value(values, "少数股东权益")
    share_capital = _sina_value(values, "实收资本(或股本)", "股本")
    treasury_shares = _sina_value(values, "减:库存股", "库存股")
    return BalanceSheetDetailRow(
        period=FiscalQuarter.from_source_date(period_date),
        report_date=period_date,
        notice_date=None,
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
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        total_equity=total_equity,
        parent_equity=parent_equity,
        minority_equity=minority_equity,
        share_capital=share_capital,
        treasury_shares=treasury_shares,
        total_current_assets=_sina_value(values, "流动资产合计"),
        total_current_liab=_sina_value(values, "流动负债合计"),
        contract_asset=_sina_value(values, "合同资产"),
        contract_liab=_sina_value(values, "合同负债"),
        trade_finasset=_sina_value(values, "交易性金融资产"),
        other_current_asset=_sina_value(values, "其他流动资产"),
        other_noncurrent_finasset=_sina_value(
            values, "其他非流动金融资产", "债权投资", "其他债权投资"
        ),
        cip=_sina_value(values, "在建工程合计", "在建工程"),
        intangible_asset=_sina_value(values, "无形资产"),
        goodwill=_sina_value(values, "商誉"),
        defer_tax_asset=_sina_value(values, "递延所得税资产"),
        defer_tax_liab=_sina_value(values, "递延所得税负债"),
        right_of_use_asset=_sina_value(values, "使用权资产"),
    )


async def fetch_financial_report(secid: SecID, periods: int = 8) -> FinancialReport:
    """Financial statements from Sina's open finance endpoint."""
    secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    try:
        async with asyncio.TaskGroup() as task_group:
            income_task = task_group.create_task(
                _fetch_sina_statement(secid, _SINA_FINANCE_INCOME, periods)
            )
            balance_task = task_group.create_task(
                _fetch_sina_statement(secid, _SINA_FINANCE_BALANCE, periods)
            )
            cashflow_task = task_group.create_task(
                _fetch_sina_statement(secid, _SINA_FINANCE_CASHFLOW, periods)
            )
    except* Exception as error_group:
        raise_first_exception(error_group)
    income_raw = income_task.result()
    balance_raw = balance_task.result()
    cashflow_raw = cashflow_task.result()
    summary = [
        _sina_summary_row(period_date, values, yoy) for period_date, values, yoy in income_raw
    ]
    income = [_sina_income_row(period_date, values, yoy) for period_date, values, yoy in income_raw]
    balance = [
        _sina_balance_row(period_date, values, yoy) for period_date, values, yoy in balance_raw
    ]
    cashflow = [
        _sina_cashflow_row(period_date, values, yoy) for period_date, values, yoy in cashflow_raw
    ]
    num_rows = len(summary) + len(income) + len(balance) + len(cashflow)
    has_more = any(len(rows) >= periods for rows in (income_raw, balance_raw, cashflow_raw))
    return FinancialReport(
        ok=True,
        secid=secid,
        name=None,
        industry=None,
        unit="CNY",
        num_rows=num_rows,
        summary=summary,
        income=income,
        balance=balance,
        cashflow=cashflow,
        has_more=has_more,
        source=SOURCE_KEY,
    )


async def fetch_balance_detail(secid: SecID, periods: int = 8) -> BalanceDetail:
    """Detailed balance-sheet rows for ROIC inputs."""
    secid.to_stock_code()
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    balance_raw = await _fetch_sina_statement(secid, _SINA_FINANCE_BALANCE, periods)
    rows = [
        _sina_balance_detail_row(period_date, values) for period_date, values, _yoy in balance_raw
    ]
    return BalanceDetail(
        ok=True,
        secid=secid,
        name=None,
        unit="CNY",
        num_rows=len(rows),
        rows=rows,
        has_more=len(balance_raw) >= periods,
        source=SOURCE_KEY,
    )
