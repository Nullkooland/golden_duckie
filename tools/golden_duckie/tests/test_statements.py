"""Statement rows: the three shapes behind ``get_report``.

The builders and the shared date parsing are pure functions, so they are tested
against synthetic EastMoney rows without touching the network.
"""

import json
from datetime import date as Date

import pydantic_core
import pytest

from golden_duckie.astock_data.models import (
    BalanceSheetRow,
    CashflowStatementRow,
    FinancialStatement,
    FiscalQuarter,
    IncomeStatementRow,
    StatementKind,
)
from golden_duckie.astock_data.sources.east_money.financials import _build_statement_row
from golden_duckie.core.types import MarketType, SecID

INCOME_ROW = {
    "REPORT_DATE": "2026-09-30 00:00:00",
    "NOTICE_DATE": "2026-10-28 00:00:00",
    "TOTAL_OPERATE_INCOME": 254_200_000_000.0,
    "TOI_RATIO": 12.34,
    "OPERATE_COST": 180_000_000_000.0,
    "PARENT_NETPROFIT": 38_000_000_000.0,
    "PARENT_NETPROFIT_RATIO": 15.55,
}

BALANCE_ROW = {
    "REPORT_DATE": "2026-06-30 00:00:00",
    "TOTAL_ASSETS": 512_000_000_000.0,
    "TOTAL_LIABILITIES": 260_000_000_000.0,
    "DEBT_ASSET_RATIO": 50.78,
}

CASHFLOW_ROW = {
    "REPORT_DATE": "2026-09-30 00:00:00",
    "NETCASH_OPERATE": 29_000_000_000.0,
    "NETCASH_OPERATE_RATIO": -3.2,
}

F10_INCOME_ROW = {
    "REPORT_DATE": "2026-09-30 00:00:00",
    "NOTICE_DATE": "2026-10-24 00:00:00",
    "TOTAL_OPERATE_INCOME": 100.0,
    "TOTAL_OPERATE_INCOME_YOY": 9.5,
    "OPERATE_PROFIT": 20.0,
    "OPERATE_PROFIT_YOY": 8.0,
    "TOTAL_PROFIT": 21.0,
    "INCOME_TAX": 4.2,
    "PARENT_NETPROFIT": 15.0,
    "PARENT_NETPROFIT_YOY": 7.0,
    "NETPROFIT": 16.0,
    "RESEARCH_EXPENSE": 2.0,
    "OPERATE_TAX_ADD": 1.0,
    "INVEST_INCOME": 0.5,
    "FAIRVALUE_CHANGE_INCOME": 0.2,
    "OTHER_INCOME": 0.1,
    "ASSET_DISPOSAL_INCOME": 5e-2,
    "CREDIT_IMPAIRMENT_LOSS": 0.3,
    "ASSET_IMPAIRMENT_LOSS": 0.1,
    "NONBUSINESS_INCOME": 0.4,
    "NONBUSINESS_EXPENSE": 0.2,
    "MINORITY_INTEREST": 1.0,
    "FE_INTEREST_EXPENSE": 0.8,
    "FE_INTEREST_INCOME": -0.3,
}


def test_income_row_is_typed_and_formatted() -> None:
    row = _build_statement_row(StatementKind.INCOME, INCOME_ROW)
    assert isinstance(row, IncomeStatementRow)
    assert row.period == FiscalQuarter(2026, 3)
    assert row.report_date == Date(2026, 9, 30)
    assert row.notice_date == Date(2026, 10, 28)
    assert row.revenue == 254_200_000_000.0
    assert row.revenue_text == "2,542.00 亿元"
    assert row.revenue_yoy == 0.1234
    assert row.net_profit_yoy == 0.1555
    assert row.income_tax is None, "a missing upstream column is None, not an error"


def test_f10_income_row_maps_detail_fields() -> None:
    row = _build_statement_row(StatementKind.INCOME, F10_INCOME_ROW)
    assert isinstance(row, IncomeStatementRow)
    assert row.revenue_yoy == 9.5e-2
    assert row.net_profit_total == 16.0
    assert row.net_profit == 15.0
    assert row.research_expense == 2.0
    assert row.taxes_surcharges == 1.0
    assert row.investment_income == 0.5
    assert row.fair_value_change_income == 0.2
    assert row.other_income == 0.1
    assert row.asset_disposal_income == 5e-2
    assert row.credit_impairment_loss == 0.3
    assert row.asset_impairment_loss == 0.1
    assert row.non_operating_income == 0.4
    assert row.non_operating_expense == 0.2
    assert row.minority_interest_income == 1.0
    assert row.interest_expense == 0.8
    assert row.interest_income == -0.3


def test_balance_row_is_typed() -> None:
    row = _build_statement_row(StatementKind.BALANCE, BALANCE_ROW)
    assert isinstance(row, BalanceSheetRow)
    assert row.period == FiscalQuarter(2026, 2)
    assert row.total_assets_text == "5,120.00 亿元"
    assert row.debt_asset_ratio == 0.5078
    assert row.accounts_payable is None


def test_cashflow_row_is_typed() -> None:
    row = _build_statement_row(StatementKind.CASHFLOW, CASHFLOW_ROW)
    assert isinstance(row, CashflowStatementRow)
    assert row.operating_cashflow == 29_000_000_000.0
    assert row.operating_cashflow_text == "290.00 亿元"
    assert row.operating_cashflow_yoy == -3.2e-2


def test_non_quarter_end_date_has_no_fiscal_period() -> None:
    row = _build_statement_row(StatementKind.INCOME, {"REPORT_DATE": "2026-07-15"})
    assert isinstance(row, IncomeStatementRow)
    assert row.period is None
    assert row.report_date == Date(2026, 7, 15)


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        (StatementKind.INCOME, IncomeStatementRow),
        (StatementKind.BALANCE, BalanceSheetRow),
        (StatementKind.CASHFLOW, CashflowStatementRow),
    ],
)
def test_statement_kind_selects_the_row_type(
    statement: StatementKind,
    expected: type[IncomeStatementRow | BalanceSheetRow | CashflowStatementRow],
) -> None:
    assert type(_build_statement_row(statement, {})) is expected


def test_result_serialises_mixed_rows() -> None:
    """The union must survive the adapter's ``pydantic_core.to_json`` path."""
    result = FinancialStatement(
        ok=True,
        secid=SecID(MarketType.SH, "601899"),
        name="紫金矿业",
        statement=StatementKind.INCOME,
        unit="CNY",
        num_rows=3,
        rows=[
            _build_statement_row(StatementKind.INCOME, INCOME_ROW),
            _build_statement_row(StatementKind.BALANCE, BALANCE_ROW),
            _build_statement_row(StatementKind.CASHFLOW, CASHFLOW_ROW),
        ],
    )
    payload = json.loads(pydantic_core.to_json(result, fallback=str))
    assert payload["statement"] == "income"
    assert [len(row) for row in payload["rows"]] == [36, 38, 31]
    assert payload["rows"][0]["period"] == {"year": 2026, "quarter": 3}
    assert payload["rows"][1]["total_assets"] == 512_000_000_000.0
