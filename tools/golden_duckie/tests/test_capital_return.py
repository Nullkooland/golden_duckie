"""NOPAT / ROIC / WACC pure-function tests (offline synthetic statements)."""

import math
from datetime import date as Date
from datetime import timedelta as TimeDelta

import polars as pl
import pytest

from golden_duckie.astock_analysis import beta, capital_return, capital_sensitivity
from golden_duckie.astock_analysis.models import (
    BetaProfile,
    BetaProvenance,
    BetaShrinkage,
    BetaSource,
    BetaWeighting,
    CapitalReturnStatus,
    CostOfDebtSource,
)
from golden_duckie.astock_analysis.presenters import beta as beta_presenter
from golden_duckie.astock_analysis.presenters import capital_sensitivity as sensitivity_presenter
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BalanceSheetDetailRow,
    CompanyType,
    FinancialReport,
    FiscalQuarter,
    IncomeStatementRow,
)
from golden_duckie.core.types import MarketType, Period, SecID

SECID = SecID(MarketType.SH, "600941")


def _income(
    year: int,
    quarter: int,
    *,
    operating_profit: float,
    finance_expense: float,
    investment_income: float,
    fair_value_change_income: float,
    other_income: float,
    asset_disposal_income: float,
    total_profit: float,
    income_tax: float,
) -> IncomeStatementRow:
    return IncomeStatementRow(
        period=FiscalQuarter(year, quarter),
        report_date=Date(year, 3 * quarter, 30 if quarter != 4 else 31),
        notice_date=None,
        revenue=1_000.0,
        revenue_text="1000.00亿",
        revenue_yoy=None,
        operating_cost=600.0,
        operating_cost_yoy=None,
        total_operating_cost=700.0,
        total_operating_cost_yoy=None,
        selling_expense=50.0,
        admin_expense=50.0,
        finance_expense=finance_expense,
        operating_profit=operating_profit,
        operating_profit_yoy=None,
        total_profit=total_profit,
        income_tax=income_tax,
        net_profit=total_profit - income_tax,
        net_profit_text="",
        net_profit_yoy=None,
        net_profit_deducted=None,
        net_profit_deducted_yoy=None,
        investment_income=investment_income,
        fair_value_change_income=fair_value_change_income,
        other_income=other_income,
        asset_disposal_income=asset_disposal_income,
        net_profit_total=total_profit - income_tax,
    )


def _balance(
    year: int,
    quarter: int,
    *,
    equity: float,
    debt: float,
    cash: float,
) -> BalanceSheetDetailRow:
    return BalanceSheetDetailRow(
        period=FiscalQuarter(year, quarter),
        report_date=Date(year, 3 * quarter, 30 if quarter != 4 else 31),
        notice_date=None,
        short_loan=None,
        short_bond_payable=None,
        noncurrent_liab_1year=None,
        long_loan=None,
        bond_payable=None,
        lease_liab=None,
        interest_bearing_debt=debt,
        interest_bearing_debt_text="",
        cash=cash,
        net_debt=debt - cash,
        net_debt_text="",
        total_assets=equity + debt,
        total_liabilities=debt,
        total_equity=equity,
        parent_equity=equity,
        minority_equity=0.0,
        share_capital=100.0,
        treasury_shares=None,
    )


def _financial(
    income: list[IncomeStatementRow], industry: CompanyType | None = None
) -> FinancialReport:
    return FinancialReport(
        ok=True,
        secid=SECID,
        name="测试运营商",
        industry=industry or CompanyType.TELECOM,
        unit="CNY",
        num_rows=len(income),
        summary=[],
        income=income,
        balance=[],
        cashflow=[],
    )


def _balance_detail(rows: list[BalanceSheetDetailRow]) -> BalanceDetail:
    return BalanceDetail(
        ok=True,
        secid=SECID,
        name="测试运营商",
        unit="CNY",
        num_rows=len(rows),
        rows=rows,
    )


def test_nopat_roic_ttm_core_ebit() -> None:
    income = [
        _income(
            2026,
            3,
            operating_profit=120.0,
            finance_expense=-5.0,
            investment_income=12.0,
            fair_value_change_income=3.0,
            other_income=1.0,
            asset_disposal_income=0.0,
            total_profit=130.0,
            income_tax=26.0,
        ),
        _income(
            2025,
            4,
            operating_profit=110.0,
            finance_expense=-5.0,
            investment_income=10.0,
            fair_value_change_income=2.0,
            other_income=1.0,
            asset_disposal_income=0.0,
            total_profit=120.0,
            income_tax=24.0,
        ),
        _income(
            2025,
            3,
            operating_profit=100.0,
            finance_expense=-5.0,
            investment_income=10.0,
            fair_value_change_income=2.0,
            other_income=1.0,
            asset_disposal_income=0.0,
            total_profit=105.0,
            income_tax=21.0,
        ),
    ]
    balance = _balance_detail(
        [
            _balance(2026, 3, equity=600.0, debt=100.0, cash=50.0),
            _balance(2025, 4, equity=550.0, debt=100.0, cash=50.0),
            _balance(2025, 3, equity=500.0, debt=100.0, cash=50.0),
        ]
    )
    result = capital_return.compute_nopat_roic(SECID, _financial(income), balance)
    assert result.status is CapitalReturnStatus.OK
    assert result.ebit_reported_ttm == 125.0
    assert result.ebit_core_ttm == 109.0
    assert result.effective_tax_rate == 0.20
    assert result.nopat_ttm == 87.2
    assert result.invested_capital_end == 650.0
    assert result.invested_capital_avg == 600.0
    assert result.roic_ttm == 0.1453
    assert result.roic_fy is not None


def test_nopat_roic_financial_institution_not_applicable() -> None:
    result = capital_return.compute_nopat_roic(
        SECID,
        _financial(
            [
                _income(
                    2026,
                    3,
                    operating_profit=100.0,
                    finance_expense=10.0,
                    investment_income=0.0,
                    fair_value_change_income=0.0,
                    other_income=0.0,
                    asset_disposal_income=0.0,
                    total_profit=110.0,
                    income_tax=22.0,
                )
            ],
            industry=CompanyType.FINANCIAL,
        ),
        _balance_detail([]),
    )
    assert result.status is CapitalReturnStatus.NOT_APPLICABLE
    assert result.ok is False
    assert result.roic_ttm is None


def test_compute_ah_market_metrics() -> None:
    metrics = capital_return.compute_ah_market_metrics(
        a_price=100.0,
        h_price=80.0,
        hkd_cny_rate=0.9,
        a_shares=80.0,
        h_shares=20.0,
    )
    assert metrics.raw_price_ratio == pytest.approx(1.25)
    assert metrics.h_price_cny == pytest.approx(72.0)
    assert metrics.a_h_premium == pytest.approx(0.3889)
    assert metrics.a_market_cap_cny == pytest.approx(8000.0)
    assert metrics.h_market_cap_cny == pytest.approx(1440.0)
    assert metrics.combined_market_cap_cny == pytest.approx(9440.0)
    no_fx = capital_return.compute_ah_market_metrics(
        a_price=100.0,
        h_price=80.0,
        hkd_cny_rate=None,
        a_shares=80.0,
        h_shares=20.0,
    )
    assert no_fx.a_h_premium is None
    assert no_fx.combined_market_cap_cny is None
    assert no_fx.raw_price_ratio == pytest.approx(1.25)


def test_wacc_formula() -> None:
    result = capital_return.compute_wacc(
        SECID,
        name="测试",
        as_of=Date(2026, 9, 30),
        industry=CompanyType.TELECOM,
        market_value_equity=900.0,
        interest_bearing_debt=100.0,
        tax_rate=0.20,
        risk_free=2e-2,
        equity_risk_premium=5e-2,
        beta=1.2,
        beta_source=BetaProvenance(kind=BetaSource.INPUT),
        cost_of_debt=4e-2,
        cost_of_debt_source=CostOfDebtSource.INPUT,
    )
    assert result.status is CapitalReturnStatus.OK
    assert result.cost_of_equity == pytest.approx(8e-2)
    assert result.equity_weight == 0.90
    assert result.debt_weight == 0.10
    assert result.wacc == pytest.approx(7.52e-2)


def test_beta_provenance_labels() -> None:
    assert BetaProvenance(kind=BetaSource.INPUT).label == "input"
    provenance = BetaProvenance(
        kind=BetaSource.LOCAL_ESTIMATE,
        frequency=Period.DAILY,
        window=252,
        shrinkage=BetaShrinkage.BLUME,
        weighting=BetaWeighting.EWMA,
    )
    assert provenance.label == "local_daily_252_blume_ewma"
    assert BetaProvenance(kind=BetaSource.DEFAULT_ONE).label == ("default_1.0_no_local_beta")


def test_wacc_floors_negative_beta() -> None:
    result = capital_return.compute_wacc(
        SECID,
        name="测试",
        as_of=Date(2026, 9, 30),
        industry=CompanyType.TELECOM,
        market_value_equity=900.0,
        interest_bearing_debt=100.0,
        tax_rate=0.20,
        risk_free=2e-2,
        equity_risk_premium=5e-2,
        beta=-0.4,
        beta_source=BetaProvenance(kind=BetaSource.INPUT),
        cost_of_debt=4e-2,
        cost_of_debt_source=CostOfDebtSource.INPUT,
    )
    assert result.beta == 0.0
    assert result.cost_of_equity == pytest.approx(2e-2)
    assert result.wacc == pytest.approx(2e-2 * 0.9 + 4e-2 * 0.1 * 0.8)
    assert any("negative_beta_floored_to_zero" in w for w in result.warnings)


def test_estimate_beta_from_prices_with_diagnostics() -> None:
    days = [Date(2026, 1, 5 + i) for i in range(8)]
    bench = [100.0, 110.0, 121.0, 133.1, 146.41, 161.051, 177.1561, 194.87171]
    stock = [50.0, 55.0, 60.5, 66.55, 73.205, 80.5255, 88.57805, 97.435855]
    result = beta.estimate_beta(
        SECID,
        name="测试",
        benchmark_secid=SecID(MarketType.SH, "000300"),
        stock_daily=pl.DataFrame({"date": days, "close": stock}),
        benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
        frequency=Period.DAILY,
        window=4,
        shrinkage_method=BetaShrinkage.BLUME,
    )
    assert result.ok is True
    assert result.frequency is Period.DAILY
    assert result.raw_beta is not None and round(result.raw_beta, 4) == 1.0
    assert result.adjusted_beta is not None and round(result.adjusted_beta, 4) == 1.0
    assert result.robust_beta is not None and round(result.robust_beta, 4) == 1.0
    assert result.num_observations == 4
    assert result.standard_error is not None
    assert result.r_squared is not None and round(result.r_squared, 4) == 1.0
    assert result.shrinkage_method is BetaShrinkage.BLUME
    assert result.zero_return_ratio == 0.0


def test_estimate_beta_rejects_intraday_period() -> None:
    days = [Date(2026, 1, 5 + i) for i in range(8)]
    bench = [100.0 + i for i in range(8)]
    stock = [50.0 + i for i in range(8)]
    with pytest.raises(ValueError, match="beta frequency"):
        beta.estimate_beta(
            SECID,
            name="测试",
            benchmark_secid=SecID(MarketType.SH, "000300"),
            stock_daily=pl.DataFrame({"date": days, "close": stock}),
            benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
            frequency=Period.MIN5,
            window=4,
        )


def test_estimate_beta_industry_bayes_with_prior() -> None:
    days = [Date(2026, 1, 5 + i) for i in range(8)]
    bench = [100.0, 110.0, 121.0, 133.1, 146.41, 161.051, 177.1561, 194.87171]
    stock = [50.0, 55.0, 60.5, 66.55, 73.205, 80.5255, 88.57805, 97.435855]
    result = beta.estimate_beta(
        SECID,
        name="测试",
        benchmark_secid=SecID(MarketType.SH, "000300"),
        stock_daily=pl.DataFrame({"date": days, "close": stock}),
        benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
        frequency=Period.DAILY,
        window=4,
        shrinkage_method=BetaShrinkage.INDUSTRY_BAYES,
        industry_prior_beta=0.5,
        prior_variance=1e-6,
    )
    assert result.ok is True
    assert result.adjusted_beta is not None
    assert 0.5 < result.adjusted_beta < 1.0
    assert result.shrinkage_prior == 0.5
    assert result.shrinkage_method is BetaShrinkage.INDUSTRY_BAYES


def test_estimate_beta_ewma_weights_recent_observations() -> None:
    days = [Date(2026, 1, 5 + i) for i in range(9)]
    bench = [100.0]
    for _ in range(8):
        bench.append(bench[-1] * 1.01)
    stock = [50.0] * 5
    for _ in range(4):
        stock.append(stock[-1] * 1.02)
    result = beta.estimate_beta(
        SECID,
        name="测试",
        benchmark_secid=SecID(MarketType.SH, "000300"),
        stock_daily=pl.DataFrame({"date": days, "close": stock}),
        benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
        frequency=Period.DAILY,
        window=7,
        weighting=BetaWeighting.EWMA,
        ewma_half_life=2.0,
        shrinkage_method=BetaShrinkage.NONE,
    )
    equal = beta.estimate_beta(
        SECID,
        name="测试",
        benchmark_secid=SecID(MarketType.SH, "000300"),
        stock_daily=pl.DataFrame({"date": days, "close": stock}),
        benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
        frequency=Period.DAILY,
        window=7,
        weighting=BetaWeighting.EQUAL,
        shrinkage_method=BetaShrinkage.NONE,
    )
    assert result.ok is True
    assert result.weighting is BetaWeighting.EWMA
    assert result.ewma_half_life == 2.0
    assert result.raw_beta is not None and equal.raw_beta is not None
    assert result.raw_beta > equal.raw_beta
    assert result.adjusted_beta is not None
    assert result.robust_beta is not None
    assert "加权方式：`ewma`" in beta_presenter.render_beta(result)


def test_estimate_beta_long_term_profile_preset() -> None:
    days = [Date(2025, 1, 1) + TimeDelta(days=i) for i in range(260)]
    bench = [100.0 * (1.0005**i) for i in range(260)]
    stock = [50.0 * (1.001**i) for i in range(260)]
    result = beta.estimate_beta(
        SECID,
        name="测试",
        benchmark_secid=SecID(MarketType.SH, "000300"),
        stock_daily=pl.DataFrame({"date": days, "close": stock}),
        benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
        profile=BetaProfile.LONG_TERM,
        industry_prior_beta=0.5,
        prior_variance=0.25,
    )
    assert result.ok is True
    assert result.frequency is Period.DAILY
    assert result.window == 252
    assert result.weighting is BetaWeighting.EWMA
    assert result.shrinkage_method is BetaShrinkage.INDUSTRY_BAYES
    assert result.num_observations == 252
    assert any("beta_profile_long_term_applied" in w for w in result.warnings)


def test_capital_sensitivity_baseline_and_driver_rows() -> None:
    result = capital_sensitivity.compute_sensitivity(
        SECID,
        name="测试运营商",
        as_of=Date(2026, 9, 30),
        industry=None,
        market_value_equity=1000.0,
        interest_bearing_debt=200.0,
        tax_rate=0.25,
        beta=1.0,
        beta_source=BetaProvenance(kind=BetaSource.INPUT),
        risk_free=2e-2,
        equity_risk_premium=5.1e-2,
        cost_of_debt=4e-2,
        cost_of_debt_source=CostOfDebtSource.INPUT,
        roic_ttm=0.10,
        roic_fy=9e-2,
        roic_normalized=8.5e-2,
    )
    assert result.ok is True
    assert result.status == CapitalReturnStatus.OK
    assert result.baseline_wacc == pytest.approx(6.42e-2)
    assert result.baseline_roic_wacc_ttm == pytest.approx(3.58e-2)
    wacc_min = result.wacc_min
    wacc_max = result.wacc_max
    baseline_wacc = result.baseline_wacc
    assert wacc_min is not None
    assert wacc_max is not None
    assert baseline_wacc is not None
    assert wacc_min < baseline_wacc < wacc_max
    drivers = {row.driver for row in result.scenarios}
    assert drivers == {"baseline", "beta", "erp", "risk_free", "cost_of_debt"}
    baseline = next(row for row in result.scenarios if row.is_baseline)
    assert baseline.roic_wacc_ttm == pytest.approx(3.58e-2)
    assert baseline.roic_wacc_fy == pytest.approx(2.58e-2)
    assert baseline.roic_wacc_normalized == pytest.approx(2.08e-2)
    beta_up = next(row for row in result.scenarios if row.driver == "beta" and row.beta > 1.0)
    assert beta_up.wacc > baseline.wacc
    assert any(row.scenario == "ERP 6.00%" for row in result.scenarios)
    sensitivity_md = sensitivity_presenter.render_capital_sensitivity(result)
    assert "ROIC TTM−WACC" in sensitivity_md
    assert "不构成交易触发" in sensitivity_md


def test_capital_sensitivity_financial_and_debt_free_cases() -> None:
    financial = capital_sensitivity.compute_sensitivity(
        SECID,
        name="测试银行",
        as_of=Date(2026, 9, 30),
        industry=CompanyType.FINANCIAL,
        market_value_equity=1000.0,
        interest_bearing_debt=None,
        tax_rate=0.25,
        beta=1.0,
        beta_source=BetaProvenance(kind=BetaSource.INPUT),
        risk_free=2e-2,
        equity_risk_premium=5.1e-2,
        cost_of_debt=None,
        cost_of_debt_source=CostOfDebtSource.NOT_APPLICABLE,
        roic_ttm=None,
        roic_fy=None,
        roic_normalized=None,
    )
    assert financial.ok is False
    assert financial.status == CapitalReturnStatus.NOT_APPLICABLE
    assert financial.scenarios == []

    debt_free = capital_sensitivity.compute_sensitivity(
        SECID,
        name="净现金测试",
        as_of=Date(2026, 9, 30),
        industry=CompanyType.CONSUMER,
        market_value_equity=1000.0,
        interest_bearing_debt=0.0,
        tax_rate=0.25,
        beta=1.0,
        beta_source=BetaProvenance(kind=BetaSource.INPUT),
        risk_free=2e-2,
        equity_risk_premium=5.1e-2,
        cost_of_debt=None,
        cost_of_debt_source=CostOfDebtSource.NOT_APPLICABLE_NO_DEBT,
        roic_ttm=0.10,
        roic_fy=None,
        roic_normalized=None,
    )
    assert debt_free.ok is True
    assert {row.driver for row in debt_free.scenarios} == {"baseline", "beta", "erp", "risk_free"}
    baseline = next(row for row in debt_free.scenarios if row.is_baseline)
    assert baseline.wacc == pytest.approx(7.1e-2)
    assert baseline.cost_of_debt is None


def test_beta_history_rolling_series_and_stability_summary() -> None:
    days = [Date(2024, 1, 1) + TimeDelta(days=i) for i in range(360)]
    bench = [100.0 * (1.0005**i) * (1.0 + 1e-3 * math.sin(i / 7.0)) for i in range(360)]
    stock = [50.0 * (1.001**i) * (1.0 + 2e-3 * math.cos(i / 5.0)) for i in range(360)]
    result = beta.compute_beta_history(
        SECID,
        name="测试运营商",
        benchmark_secid=SecID(MarketType.SH, "000300"),
        stock_daily=pl.DataFrame({"date": days, "close": stock}),
        benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
        daily_windows=(60, 120),
        weekly_window=20,
        tail_points=30,
    )
    assert result.ok is True
    assert len(result.series) == 3
    assert [item.frequency for item in result.series] == [
        Period.DAILY,
        Period.DAILY,
        Period.WEEKLY,
    ]
    daily_60 = result.series[0]
    assert daily_60.num_points_total > 0
    assert daily_60.num_points_returned == 30
    assert daily_60.truncated is True
    assert len(daily_60.points) == 30
    assert daily_60.latest_beta is not None
    assert daily_60.beta_min is not None and daily_60.beta_max is not None
    assert daily_60.beta_min <= daily_60.beta_max
    assert daily_60.latest_r2 is not None
    assert daily_60.num_sign_flips >= 0
    assert result.cross_frequency_diff is not None
    assert result.cross_frequency_note is not None
    history_md = beta_presenter.render_beta_history(result)
    assert "日频/周频差异" in history_md
    assert "不构成交易触发" in history_md


def test_beta_history_insufficient_window_returns_warning() -> None:
    days = [Date(2024, 1, 1) + TimeDelta(days=i) for i in range(40)]
    bench = [100.0 + i for i in range(40)]
    stock = [50.0 + i * 0.5 for i in range(40)]
    result = beta.compute_beta_history(
        SECID,
        name="短样本",
        benchmark_secid=SecID(MarketType.SH, "000300"),
        stock_daily=pl.DataFrame({"date": days, "close": stock}),
        benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
        daily_windows=(60,),
        weekly_window=None,
    )
    assert result.ok is False
    assert result.series == []
    assert any("insufficient_price_rows" in warning for warning in result.warnings)
    with pytest.raises(ValueError, match="daily beta windows"):
        beta.compute_beta_history(
            SECID,
            name="坏窗口",
            benchmark_secid=SecID(MarketType.SH, "000300"),
            stock_daily=pl.DataFrame({"date": days, "close": stock}),
            benchmark_daily=pl.DataFrame({"date": days, "close": bench}),
            daily_windows=(1,),
            weekly_window=None,
        )
