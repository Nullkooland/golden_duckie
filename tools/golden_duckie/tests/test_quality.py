"""Quality de-risking screen: 7 elimination metrics + 3 exemption rules."""

from datetime import date as Date

from golden_duckie.astock_analysis import quality
from golden_duckie.astock_analysis.models import (
    QualityScreenBatchFailure,
    QualityScreenBatchSuccess,
)
from golden_duckie.astock_analysis.presenters import quality as quality_presenter
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BalanceSheetDetailRow,
    CashflowStatementRow,
    CompanyType,
    DividendHistory,
    DividendRecord,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.core.types import MarketType, SecID


def _summary(
    year: int,
    *,
    roe: float | None = 0.20,
    gross_margin: float | None = 0.40,
    bps: float | None = 10.0,
    eps: float = 10.0,
    net_profit: float = 100.0,
) -> FinancialSummaryRow:
    return FinancialSummaryRow(
        period=FiscalQuarter(year, 4),
        report_date=Date(year, 12, 31),
        notice_date=None,
        revenue=net_profit * 10,
        revenue_text="",
        revenue_yoy=None,
        revenue_qoq=None,
        net_profit=net_profit,
        net_profit_text="",
        net_profit_yoy=None,
        net_profit_qoq=None,
        eps=eps,
        bps=bps,
        roe=roe,
        gross_margin=gross_margin,
        operating_cashflow_per_share=None,
    )


def _income(
    year: int,
    *,
    finance_expense: float | None = 5.0,
    total_profit: float = 120.0,
    revenue: float = 667.0,
    net_profit: float = 100.0,
) -> IncomeStatementRow:
    return IncomeStatementRow(
        period=FiscalQuarter(year, 4),
        report_date=Date(year, 12, 31),
        notice_date=None,
        revenue=revenue,
        revenue_text="",
        revenue_yoy=None,
        operating_cost=None,
        operating_cost_yoy=None,
        total_operating_cost=None,
        total_operating_cost_yoy=None,
        selling_expense=None,
        admin_expense=None,
        finance_expense=finance_expense,
        operating_profit=None,
        operating_profit_yoy=None,
        total_profit=total_profit,
        income_tax=None,
        net_profit=net_profit,
        net_profit_text="",
        net_profit_yoy=None,
        net_profit_deducted=None,
        net_profit_deducted_yoy=None,
    )


def _cashflow(
    year: int, *, operating_cashflow: float = 120.0, capital_expenditure: float = 20.0
) -> CashflowStatementRow:
    return CashflowStatementRow(
        period=FiscalQuarter(year, 4),
        report_date=Date(year, 12, 31),
        notice_date=None,
        operating_cashflow=operating_cashflow,
        operating_cashflow_text="",
        operating_cashflow_yoy=None,
        investing_cashflow=None,
        investing_cashflow_yoy=None,
        financing_cashflow=None,
        financing_cashflow_yoy=None,
        cash_change=None,
        cash_change_yoy=None,
        cash_received_from_sales=None,
        cash_received_from_sales_yoy=None,
        staff_cash=None,
        staff_cash_yoy=None,
        capital_expenditure=capital_expenditure,
        capital_expenditure_yoy=None,
        investment_income_cash=None,
    )


def _balance_row(
    year: int,
    *,
    share_capital: float = 100.0,
    parent_equity: float = 1000.0,
) -> BalanceSheetDetailRow:
    return BalanceSheetDetailRow(
        period=FiscalQuarter(year, 4),
        report_date=Date(year, 12, 31),
        notice_date=None,
        short_loan=None,
        short_bond_payable=None,
        noncurrent_liab_1year=None,
        long_loan=None,
        bond_payable=None,
        lease_liab=None,
        interest_bearing_debt=None,
        interest_bearing_debt_text="",
        cash=None,
        net_debt=None,
        net_debt_text="",
        total_assets=None,
        total_liabilities=None,
        total_equity=None,
        parent_equity=parent_equity,
        minority_equity=None,
        share_capital=share_capital,
        treasury_shares=None,
    )


def _report(
    summary: list[FinancialSummaryRow],
    income: list[IncomeStatementRow],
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
        num_rows=len(summary) + len(income) + len(cashflow) + len(summary),
        summary=summary,
        income=income,
        balance=[],
        cashflow=cashflow,
        has_more=False,
    )


def _balance(rows: list[BalanceSheetDetailRow]) -> BalanceDetail:
    return BalanceDetail(
        ok=True,
        secid=SecID(MarketType.SH, "600000"),
        name="测试公司",
        unit="CNY",
        num_rows=len(rows),
        rows=rows,
        has_more=False,
    )


def _years(count: int = 6) -> list[int]:
    return list(range(2025, 2025 - count, -1))


def test_screen_quality_healthy_company_passes() -> None:
    years = _years()
    report = _report(
        [_summary(year) for year in years],
        [_income(year) for year in years],
        [_cashflow(year) for year in years],
    )
    balance = _balance([_balance_row(year) for year in years])
    result = quality.screen_stock(report, balance)
    assert result.verdict == "pass"
    assert result.failed_metric_codes == []
    assert all(metric.status == "pass" for metric in result.metrics)
    assert result.metrics[0].value_text == "20.00%"
    assert "结论：通过" in quality_presenter.render_quality_screen(result)


def test_screen_quality_weak_company_excluded() -> None:
    years = _years()
    report = _report(
        [_summary(year, roe=4e-2, gross_margin=0.10) for year in years],
        [
            _income(year, finance_expense=80.0, total_profit=30.0, revenue=3000.0, net_profit=100.0)
            for year in years
        ],
        [_cashflow(year, operating_cashflow=30.0, capital_expenditure=5.0) for year in years],
    )
    balance = _balance([_balance_row(year) for year in years])
    result = quality.screen_stock(report, balance)
    assert result.verdict == "exclude"
    assert set(result.failed_metric_codes) == {
        "roe_10y",
        "interest_coverage",
        "gross_margin",
        "operating_cashflow_to_net_profit",
        "net_margin",
    }


def test_exemption_a_for_roe_and_b_for_net_margin() -> None:
    # Listed <10 years: 3 annual reports, ROE fail but gross margin > 30 and
    # last two OCF > 0 -> exemption A.
    years = _years(3)
    report = _report(
        [_summary(year, roe=5e-2, gross_margin=0.40) for year in years],
        [
            _income(2025, revenue=2000.0, net_profit=120.0),
            _income(2024, revenue=2000.0, net_profit=120.0),
            _income(2023, revenue=2000.0, net_profit=10.0),
        ],
        [_cashflow(year, operating_cashflow=100.0, capital_expenditure=10.0) for year in years],
    )
    balance = _balance([_balance_row(year) for year in years])
    result = quality.screen_stock(report, balance)
    by_code = {metric.metric_code: metric for metric in result.metrics}
    assert by_code["roe_10y"].status == "exempt"
    assert by_code["net_margin"].status == "exempt"
    assert result.verdict == "exempt_pass"


def test_exemption_c_requires_thin_margin_model_flag() -> None:
    years = _years()
    report = _report(
        [_summary(year, roe=0.25, gross_margin=0.10) for year in years],
        [_income(year, revenue=2000.0, net_profit=100.0) for year in years],
        [_cashflow(year, operating_cashflow=200.0, capital_expenditure=20.0) for year in years],
    )
    balance = _balance([_balance_row(year) for year in years])

    strict = quality.screen_stock(report, balance)
    by_code = {metric.metric_code: metric for metric in strict.metrics}
    assert by_code["gross_margin"].status == "fail"
    assert strict.verdict == "exclude"

    exempt = quality.screen_stock(report, balance, thin_margin_model=True)
    by_code = {metric.metric_code: metric for metric in exempt.metrics}
    assert by_code["gross_margin"].status == "exempt"
    assert exempt.verdict == "exempt_pass"


def test_bank_interest_coverage_and_gross_margin_are_na() -> None:
    years = _years()
    report = _report(
        [_summary(year, gross_margin=None) for year in years],
        [_income(year, finance_expense=None) for year in years],
        [_cashflow(year) for year in years],
        industry=CompanyType.FINANCIAL,
    )
    balance = _balance([_balance_row(year) for year in years])
    result = quality.screen_stock(report, balance)
    by_code = {metric.metric_code: metric for metric in result.metrics}
    assert by_code["interest_coverage"].status == "na"
    assert by_code["gross_margin"].status == "na"
    assert result.verdict == "pass"


def test_share_dilution_cross_check_marks_ambiguous_as_insufficient() -> None:
    years = _years()
    # Book share capital doubles but equity/BPS implies flat share count.
    report = _report(
        [_summary(year, bps=10.0) for year in years],
        [_income(year) for year in years],
        [_cashflow(year) for year in years],
    )
    balance = _balance(
        [
            _balance_row(
                year,
                share_capital=100.0 if year == 2020 else 200.0,
                parent_equity=1000.0,
            )
            for year in years
        ]
    )
    result = quality.screen_stock(report, balance)
    by_code = {metric.metric_code: metric for metric in result.metrics}
    assert by_code["share_dilution"].status == "insufficient"
    assert result.verdict == "pass"
    assert "有数据缺口" in quality_presenter.render_quality_screen(result)


def _dividend(year: int, *, bonus: float = 0.0, transfer: float = 0.0) -> DividendRecord:
    return DividendRecord(
        report_date=Date(year - 1, 12, 31),
        progress="实施分配",
        plan="",
        cash_dividend_per_10=None,
        dividend_yield=None,
        bonus_per_10=bonus,
        transfer_per_10=transfer,
        record_date=None,
        ex_dividend_date=Date(year, 7, 1),
        notice_date=None,
        eps=None,
        bps=None,
        net_profit_yoy=None,
    )


def test_share_split_is_stripped_from_dilution() -> None:
    years = _years()
    report = _report(
        [_summary(year, bps=3.3333 if year == 2025 else 10.0) for year in years],
        [_income(year) for year in years],
        [_cashflow(year) for year in years],
    )
    balance = _balance(
        [_balance_row(year, share_capital=300.0 if year == 2025 else 100.0) for year in years]
    )
    dividends = DividendHistory(
        ok=True,
        secid=SecID(MarketType.SH, "600000"),
        name="测试公司",
        num_records=1,
        records=[_dividend(2025, bonus=8.0, transfer=12.0)],
    )
    result = quality.screen_stock(report, balance, dividends=dividends)
    by_code = {metric.metric_code: metric for metric in result.metrics}
    assert by_code["share_dilution"].status == "pass"
    assert "10送8转12" in by_code["share_dilution"].detail
    assert result.verdict == "pass"


def test_cyclical_uses_5y_mid_cycle_roe() -> None:
    years = _years(10)
    non_cyclical_report = _report(
        [_summary(year, roe=9e-2 if year >= 2021 else 4e-2) for year in years],
        [_income(year) for year in years],
        [_cashflow(year) for year in years],
        industry=CompanyType.CONSUMER,
    )
    balance = _balance([_balance_row(year) for year in years])
    non_cyclical = quality.screen_stock(non_cyclical_report, balance)
    assert non_cyclical.industry is CompanyType.CONSUMER
    by_code = {metric.metric_code: metric for metric in non_cyclical.metrics}
    assert by_code["roe_10y"].status == "fail"
    assert non_cyclical.verdict == "exclude"

    cyclical_report = _report(
        [_summary(year, roe=9e-2 if year >= 2021 else 4e-2) for year in years],
        [_income(year) for year in years],
        [_cashflow(year) for year in years],
        industry=CompanyType.CYCLICAL,
    )
    cyclical = quality.screen_stock(cyclical_report, balance)
    assert cyclical.industry is CompanyType.CYCLICAL
    by_code = {metric.metric_code: metric for metric in cyclical.metrics}
    assert by_code["roe_10y"].label == "5 年中周期平均 ROE"
    assert by_code["roe_10y"].status == "pass"
    assert cyclical.verdict == "pass"
    assert "周期股：是" in quality_presenter.render_quality_screen(cyclical)


def test_equity_method_company_operating_cashflow_and_fcf_become_insufficient() -> None:
    years = _years()
    report = _report(
        [_summary(year) for year in years],
        [_income(year, revenue=100.0, net_profit=200.0, total_profit=200.0) for year in years],
        [_cashflow(year, operating_cashflow=10.0, capital_expenditure=20.0) for year in years],
    )
    balance = _balance([_balance_row(year) for year in years])
    result = quality.screen_stock(report, balance)
    by_code = {metric.metric_code: metric for metric in result.metrics}
    assert by_code["free_cash_flow_5y"].status == "insufficient"
    assert by_code["operating_cashflow_to_net_profit"].status == "insufficient"
    assert "权益法" in by_code["free_cash_flow_5y"].detail
    assert result.verdict == "pass"
    assert "有数据缺口" in quality_presenter.render_quality_screen(result)


def test_batch_quality_summary_isolates_failures() -> None:
    years = _years()
    report = _report(
        [_summary(year) for year in years],
        [_income(year) for year in years],
        [_cashflow(year) for year in years],
    )
    balance = _balance([_balance_row(year) for year in years])
    screened = quality.screen_stock(report, balance)
    secid_bad = SecID(MarketType.SH, "600001")
    items = [
        QualityScreenBatchSuccess(secid=screened.secid, ok=True, screen=screened),
        QualityScreenBatchFailure(
            secid=secid_bad,
            ok=False,
            error="network | timeout\nretry later",
        ),
    ]
    from golden_duckie.astock_analysis.presenters import quality as quality_presenter

    markdown = quality_presenter.build_batch_markdown(items)
    assert "合计：2；成功：1；失败：1" in markdown
    assert f"| `{screened.secid}` | 测试公司 | `pass` | — | — |" in markdown
    assert f"| `{secid_bad}` | — | `failed` | — | network \\| timeout retry later |" in markdown
