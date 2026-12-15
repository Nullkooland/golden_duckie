"""Earnings-season review: consistency checks, discipline checks, anomalies."""

from datetime import date as Date

import pytest

from golden_duckie.astock_analysis import financial_review
from golden_duckie.astock_analysis.models import FinancialReviewStatus
from golden_duckie.astock_analysis.presenters import financial_review as review_presenter
from golden_duckie.astock_data.models import (
    BalanceSheetRow,
    CashflowStatementRow,
    CompanyType,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.core.types import MarketType, SecID


def _summary(
    period: FiscalQuarter,
    *,
    revenue: float = 1000.0,
    revenue_yoy: float = 0.1,
    net_profit: float = 100.0,
    net_profit_yoy: float = 0.1,
    gross_margin: float | None = 0.3,
    roe: float | None = 0.12,
    operating_cashflow_per_share: float = 1.2,
) -> FinancialSummaryRow:
    return FinancialSummaryRow(
        period=period,
        report_date=Date(2026, 9, 30),
        notice_date=Date(2026, 10, 24),
        revenue=revenue,
        revenue_text="",
        revenue_yoy=revenue_yoy,
        revenue_qoq=None,
        net_profit=net_profit,
        net_profit_text="",
        net_profit_yoy=net_profit_yoy,
        net_profit_qoq=None,
        eps=1.0,
        bps=10.0,
        roe=roe,
        gross_margin=gross_margin,
        operating_cashflow_per_share=operating_cashflow_per_share,
    )


def _income(
    period: FiscalQuarter,
    *,
    revenue: float = 1000.0,
    operating_cost: float | None = 700.0,
    net_profit: float = 100.0,
    deducted_net_profit: float | None = 95.0,
    deducted_net_profit_yoy: float | None = 0.1,
) -> IncomeStatementRow:
    return IncomeStatementRow(
        period=period,
        report_date=Date(2026, 9, 30),
        notice_date=Date(2026, 10, 24),
        revenue=revenue,
        revenue_text="",
        revenue_yoy=0.1,
        operating_cost=operating_cost,
        operating_cost_yoy=None,
        total_operating_cost=None,
        total_operating_cost_yoy=None,
        selling_expense=None,
        admin_expense=None,
        finance_expense=None,
        operating_profit=None,
        operating_profit_yoy=None,
        total_profit=None,
        income_tax=None,
        net_profit=net_profit,
        net_profit_text="",
        net_profit_yoy=0.1,
        net_profit_deducted=deducted_net_profit,
        net_profit_deducted_yoy=deducted_net_profit_yoy,
    )


def _balance(
    period: FiscalQuarter,
    *,
    accounts_receivable_yoy: float | None = 5e-2,
    inventory_yoy: float | None = 5e-2,
    debt_ratio: float | None = 0.4,
    current_ratio: float | None = 1.5,
) -> BalanceSheetRow:
    total_assets = 2000.0
    total_liabilities = total_assets * (debt_ratio or 0.0)
    return BalanceSheetRow(
        period=period,
        report_date=Date(2026, 9, 30),
        notice_date=Date(2026, 10, 24),
        total_assets=total_assets,
        total_assets_text="",
        total_assets_yoy=None,
        total_liabilities=total_liabilities,
        total_liabilities_text="",
        total_liabilities_yoy=None,
        total_equity=total_assets - total_liabilities,
        total_equity_text="",
        total_equity_yoy=None,
        debt_asset_ratio=debt_ratio,
        current_ratio=current_ratio,
        cash=300.0,
        cash_yoy=None,
        accounts_receivable=100.0 if accounts_receivable_yoy is not None else None,
        accounts_receivable_yoy=accounts_receivable_yoy,
        inventory=200.0 if inventory_yoy is not None else None,
        inventory_yoy=inventory_yoy,
        fixed_assets=None,
        accounts_payable=None,
        accounts_payable_yoy=None,
        advance_receipts=None,
    )


def _cashflow(
    period: FiscalQuarter,
    *,
    operating_cashflow: float = 120.0,
    operating_cashflow_yoy: float = 0.1,
    cash_received_from_sales: float | None = 1000.0,
    capital_expenditure_yoy: float = 0.1,
) -> CashflowStatementRow:
    return CashflowStatementRow(
        period=period,
        report_date=Date(2026, 9, 30),
        notice_date=Date(2026, 10, 24),
        operating_cashflow=operating_cashflow,
        operating_cashflow_text="",
        operating_cashflow_yoy=operating_cashflow_yoy,
        investing_cashflow=None,
        investing_cashflow_yoy=None,
        financing_cashflow=None,
        financing_cashflow_yoy=None,
        cash_change=None,
        cash_change_yoy=None,
        cash_received_from_sales=cash_received_from_sales,
        cash_received_from_sales_yoy=None,
        staff_cash=None,
        staff_cash_yoy=None,
        capital_expenditure=50.0,
        capital_expenditure_yoy=capital_expenditure_yoy,
        investment_income_cash=None,
    )


def _report(
    summary: list[FinancialSummaryRow],
    income: list[IncomeStatementRow],
    balance: list[BalanceSheetRow],
    cashflow: list[CashflowStatementRow],
    *,
    industry: CompanyType | None = None,
    name: str = "测试公司",
) -> FinancialReport:
    return FinancialReport(
        ok=True,
        secid=SecID(MarketType.SH, "600000"),
        name=name,
        industry=industry,
        unit="CNY",
        num_rows=len(summary) + len(income) + len(balance) + len(cashflow),
        summary=summary,
        income=income,
        balance=balance,
        cashflow=cashflow,
        has_more=False,
    )


def _healthy_report() -> FinancialReport:
    return _report(
        [
            _summary(FiscalQuarter(2026, 3)),
            _summary(
                FiscalQuarter(2025, 3),
                revenue=1000.0 / 1.1,
                net_profit=100.0 / 1.1,
                gross_margin=0.29,
            ),
        ],
        [_income(FiscalQuarter(2026, 3))],
        [_balance(FiscalQuarter(2026, 3))],
        [_cashflow(FiscalQuarter(2026, 3))],
    )


def test_review_healthy_report_has_no_anomaly() -> None:
    report = _healthy_report()
    result = financial_review.review_report(report)
    assert result.ok is True
    assert result.period == FiscalQuarter(2026, 3)
    assert result.consistency_ok is True
    assert result.warning_finding_codes == []
    assert all(f.status in ("pass", "na", "info") for f in result.findings)
    assert "财报审阅" in review_presenter.render_review(result, report)
    assert "无" in review_presenter.render_review(result, report)
    assert "## 近 5 期趋势" in review_presenter.render_review(result, report)
    assert "## 追踪记录草稿" in review_presenter.render_review(result, report)


def test_review_flags_anomalies_and_discipline_breaches() -> None:
    report = _report(
        [
            _summary(
                FiscalQuarter(2026, 3),
                revenue_yoy=-0.15,
                net_profit_yoy=0.4,
                gross_margin=0.2,
                operating_cashflow_per_share=0.2,
            ),
            _summary(
                FiscalQuarter(2025, 3),
                revenue=1000.0 / 0.85,
                net_profit=100.0 / 1.4,
                gross_margin=0.3,
            ),
        ],
        [
            _income(
                FiscalQuarter(2026, 3),
                operating_cost=800.0,
                deducted_net_profit=60.0,
                deducted_net_profit_yoy=0.0,
            )
        ],
        [
            _balance(
                FiscalQuarter(2026, 3),
                accounts_receivable_yoy=0.3,
                inventory_yoy=0.1,
                debt_ratio=0.75,
                current_ratio=0.8,
            )
        ],
        [
            _cashflow(
                FiscalQuarter(2026, 3),
                operating_cashflow=20.0,
                operating_cashflow_yoy=-0.2,
                cash_received_from_sales=700.0,
                capital_expenditure_yoy=0.8,
            )
        ],
    )
    result = financial_review.review_report(report)
    assert result.consistency_ok is True
    for code in (
        "operating_cashflow_to_net_profit_ratio",
        "non_recurring_ratio",
        "cash_collection",
        "accounts_receivable_vs_revenue",
        "inventory_vs_revenue",
        "gross_margin_yoy",
        "leverage",
        "profit_up_operating_cashflow_down",
        "deducted_net_profit_divergence",
        "revenue_down_profit_up",
    ):
        assert code in result.warning_finding_codes, code
    by_code = {f.finding_code: f for f in result.findings}
    assert by_code["operating_cashflow_to_net_profit_ratio"].status == "fail"
    assert by_code["capital_expenditure_surge"].status == "info"
    assert "capital_expenditure_surge" not in result.warning_finding_codes
    assert "净利增长但经营现金流下滑" in review_presenter.render_review(result, report)


def test_review_flags_inconsistent_tables() -> None:
    report = _report(
        [_summary(FiscalQuarter(2026, 3), revenue=1000.0, gross_margin=0.3)],
        [_income(FiscalQuarter(2026, 3), revenue=900.0)],
        [_balance(FiscalQuarter(2026, 3))],
        [_cashflow(FiscalQuarter(2026, 3))],
    )
    result = financial_review.review_report(report)
    assert result.consistency_ok is False
    by_code = {f.finding_code: f for f in result.findings}
    assert by_code["check_revenue_match"].status == "fail"
    assert by_code["check_gross_margin_match"].status == "fail"


def test_review_bank_marks_bank_only_checks_na() -> None:
    report = _report(
        [
            _summary(FiscalQuarter(2026, 3), gross_margin=None),
        ],
        [_income(FiscalQuarter(2026, 3), operating_cost=None, deducted_net_profit=95.0)],
        [
            _balance(
                FiscalQuarter(2026, 3),
                accounts_receivable_yoy=None,
                inventory_yoy=None,
                debt_ratio=0.933,
                current_ratio=None,
            )
        ],
        [_cashflow(FiscalQuarter(2026, 3), cash_received_from_sales=None)],
        industry=CompanyType.FINANCIAL,
    )
    result = financial_review.review_report(report)
    by_code = {f.finding_code: f for f in result.findings}
    assert by_code["operating_cashflow_to_net_profit_ratio"].status == "na"
    assert by_code["cash_collection"].status == "na"
    assert by_code["leverage"].status == "na"
    assert by_code["check_gross_margin_match"].status == "na"
    assert by_code["accounts_receivable_vs_revenue"].status == "na"


def test_review_negative_profit_marks_ratios_na() -> None:
    report = _report(
        [
            _summary(
                FiscalQuarter(2026, 3),
                net_profit=-100.0,
                net_profit_yoy=-1.6e-2,
                gross_margin=-2e-2,
            )
        ],
        [
            _income(
                FiscalQuarter(2026, 3),
                operating_cost=1020.0,
                net_profit=-100.0,
                deducted_net_profit=-91.0,
                deducted_net_profit_yoy=-1.5e-2,
            )
        ],
        [_balance(FiscalQuarter(2026, 3), debt_ratio=0.55, current_ratio=0.72)],
        [_cashflow(FiscalQuarter(2026, 3), operating_cashflow=30.0)],
    )
    result = financial_review.review_report(report)
    by_code = {f.finding_code: f for f in result.findings}
    assert by_code["operating_cashflow_to_net_profit_ratio"].status == "na"
    assert by_code["non_recurring_ratio"].status == "na"
    assert result.consistency_ok is True


def test_review_annual_report_maps_q4_to_fy_statements() -> None:
    report = _report(
        [
            _summary(
                FiscalQuarter(2025, 4),
                revenue=1000.0,
                revenue_yoy=0.1,
                net_profit=100.0,
                net_profit_yoy=0.1,
            ),
            _summary(FiscalQuarter(2024, 4), revenue=1000.0 / 1.1, net_profit=100.0 / 1.1),
        ],
        [_income(FiscalQuarter(2025, 4))],
        [_balance(FiscalQuarter(2025, 4))],
        [_cashflow(FiscalQuarter(2025, 4))],
    )
    result = financial_review.review_report(report)
    assert result.period == FiscalQuarter(2025, 4)
    by_code = {f.finding_code: f for f in result.findings}
    assert by_code["check_revenue_match"].status == "pass"
    assert by_code["check_net_profit_match"].status == "pass"
    assert by_code["check_gross_margin_match"].status == "pass"
    assert by_code["operating_cashflow_to_net_profit_ratio"].status == "pass"
    assert by_code["non_recurring_ratio"].status == "pass"
    assert by_code["accounts_receivable_vs_revenue"].status == "pass"
    assert result.consistency_ok is True
    assert "2025Q4" in review_presenter.render_review(result, report)


def test_review_explicit_period_and_fy_alias() -> None:
    report = _report(
        [
            _summary(FiscalQuarter(2026, 3)),
            _summary(
                FiscalQuarter(2025, 3),
                revenue=1000.0 / 1.1,
                net_profit=100.0 / 1.1,
                gross_margin=0.29,
            ),
        ],
        [_income(FiscalQuarter(2026, 3)), _income(FiscalQuarter(2025, 3))],
        [_balance(FiscalQuarter(2026, 3)), _balance(FiscalQuarter(2025, 3))],
        [_cashflow(FiscalQuarter(2026, 3)), _cashflow(FiscalQuarter(2025, 3))],
    )
    earlier = financial_review.review_report(report, FiscalQuarter(2025, 3))
    assert earlier.period == FiscalQuarter(2025, 3)
    assert "2025Q3" in review_presenter.render_review(earlier, report)

    annual = _report(
        [
            _summary(FiscalQuarter(2025, 4), revenue=1000.0, net_profit=100.0),
            _summary(FiscalQuarter(2024, 4), revenue=1000.0 / 1.1, net_profit=100.0 / 1.1),
        ],
        [_income(FiscalQuarter(2025, 4))],
        [_balance(FiscalQuarter(2025, 4))],
        [_cashflow(FiscalQuarter(2025, 4))],
    )
    by_fy = financial_review.review_report(annual, FiscalQuarter(2025, 4))
    assert by_fy.period == FiscalQuarter(2025, 4)

    first_half_report = _report(
        [_summary(FiscalQuarter(2026, 2), revenue=1000.0, net_profit=100.0)],
        [_income(FiscalQuarter(2026, 2))],
        [_balance(FiscalQuarter(2026, 2))],
        [_cashflow(FiscalQuarter(2026, 2))],
    )
    first_half_review = financial_review.review_report(first_half_report, FiscalQuarter(2026, 2))
    assert first_half_review.period == FiscalQuarter(2026, 2)
    first_half_findings = {finding.finding_code: finding for finding in first_half_review.findings}
    assert first_half_findings["check_revenue_match"].status == "pass"

    with pytest.raises(ValueError):
        financial_review.review_report(annual, FiscalQuarter(1999, 1))


def test_review_equity_method_marks_operating_cashflow_checks_na() -> None:
    report = _report(
        [
            _summary(
                FiscalQuarter(2026, 3),
                revenue=100.0,
                net_profit=200.0,
                gross_margin=0.5,
                operating_cashflow_per_share=0.6,
            )
        ],
        [
            _income(
                FiscalQuarter(2026, 3),
                revenue=100.0,
                operating_cost=50.0,
                net_profit=200.0,
                deducted_net_profit=200.0,
            )
        ],
        [_balance(FiscalQuarter(2026, 3))],
        [
            _cashflow(
                FiscalQuarter(2026, 3), operating_cashflow=120.0, cash_received_from_sales=100.0
            )
        ],
    )
    result = financial_review.review_report(report)
    by_code = {f.finding_code: f for f in result.findings}
    assert by_code["operating_cashflow_to_net_profit_ratio"].status == "na"
    assert "权益法" in by_code["operating_cashflow_to_net_profit_ratio"].detail
    assert by_code["cash_collection"].status == "na"
    assert result.consistency_ok is True


def test_review_yoy_field_mismatch_is_flagged() -> None:
    report = _report(
        [
            _summary(
                FiscalQuarter(2026, 3),
                revenue=1000.0,
                revenue_yoy=0.1,
                net_profit=100.0,
                net_profit_yoy=0.1,
            ),
            _summary(FiscalQuarter(2025, 3), revenue=500.0, net_profit=100.0 / 1.1),
        ],
        [_income(FiscalQuarter(2026, 3))],
        [_balance(FiscalQuarter(2026, 3))],
        [_cashflow(FiscalQuarter(2026, 3))],
    )
    result = financial_review.review_report(report)
    by_code = {f.finding_code: f for f in result.findings}
    assert by_code["check_revenue_yoy"].status == "fail"
    assert result.consistency_ok is False


def test_review_empty_report_is_handled() -> None:
    report = _report([], [], [], [])
    result = financial_review.review_report(report)
    assert result.ok is False
    assert result.status is FinancialReviewStatus.NO_DATA
    assert result.period is None
    assert "无可用财报数据" in review_presenter.render_review(result, report)
