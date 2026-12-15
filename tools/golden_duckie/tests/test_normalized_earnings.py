"""Cyclical normalized earnings: computation, traps and presenter."""

from dataclasses import replace
from datetime import date as Date
from typing import cast

import pytest
from pydantic import TypeAdapter, ValidationError

from golden_duckie.astock_analysis import normalized_earnings
from golden_duckie.astock_analysis.models import (
    NormalizedEarnings,
    NormalizedEarningsStatus,
)
from golden_duckie.astock_analysis.presenters.normalized_earnings import (
    render_normalized_earnings,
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
from golden_duckie.core.types import MarketType, SecID
from golden_duckie.interfaces.mcp import JsonInteger, JsonNumber

_SHARES = 10_000_000_000.0
_PRICE = 10.0
_MARKET_CAP = _PRICE * _SHARES
_AS_OF = Date(2026, 12, 31)


def _summary(
    period: FiscalQuarter,
    *,
    net_profit: float,
    eps: float,
    revenue: float | None = None,
    roe: float = 0.15,
    gross_margin: float = 0.30,
) -> FinancialSummaryRow:
    return FinancialSummaryRow(
        period=period,
        report_date=Date(period.year, 12, 31) if period.is_annual else None,
        notice_date=None,
        revenue=revenue if revenue is not None else net_profit * 4,
        revenue_text="",
        revenue_yoy=None,
        revenue_qoq=None,
        net_profit=net_profit,
        net_profit_text="",
        net_profit_yoy=None,
        net_profit_qoq=None,
        eps=eps,
        bps=None,
        roe=roe,
        gross_margin=gross_margin,
        operating_cashflow_per_share=None,
    )


def _cashflow(
    year: int,
    *,
    operating_cashflow: float,
    capital_expenditure: float = 2_000_000_000.0,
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


def _dividend(
    report_date: Date,
    ex_date: Date,
    cash_per_10: float,
    *,
    implemented: bool = True,
) -> DividendRecord:
    return DividendRecord(
        report_date=report_date,
        progress="实施分配" if implemented else "董事会预案",
        plan="",
        cash_dividend_per_10=cash_per_10,
        dividend_yield=None,
        bonus_per_10=None,
        transfer_per_10=None,
        record_date=ex_date if implemented else None,
        ex_dividend_date=ex_date if implemented else None,
        notice_date=None,
        eps=None,
        bps=None,
        net_profit_yoy=None,
        status=(
            DividendStatus.IMPLEMENTED if implemented else DividendStatus.APPROVED_NOT_IMPLEMENTED
        ),
    )


def _financial(*, include_current_quarter: bool = True) -> FinancialReport:
    annual_profits = {
        2021: (3_000_000_000.0, 0.30),
        2022: (6_000_000_000.0, 0.60),
        2023: (4_000_000_000.0, 0.40),
        2024: (8_000_000_000.0, 0.80),
        2025: (10_000_000_000.0, 1.00),
    }
    summary = [
        _summary(FiscalQuarter(year, 4), net_profit=profit, eps=eps)
        for year, (profit, eps) in annual_profits.items()
    ]
    if include_current_quarter:
        summary.extend(
            [
                _summary(FiscalQuarter(2026, 3), net_profit=5_000_000_000.0, eps=0.50),
                _summary(FiscalQuarter(2025, 3), net_profit=4_000_000_000.0, eps=0.40),
                _summary(FiscalQuarter(2025, 1), net_profit=1_000_000_000.0, eps=0.10),
            ]
        )
    cashflow = [
        _cashflow(2021, operating_cashflow=5_000_000_000.0),
        _cashflow(2022, operating_cashflow=7_000_000_000.0),
        _cashflow(2023, operating_cashflow=4_000_000_000.0),
        _cashflow(2024, operating_cashflow=9_000_000_000.0),
        _cashflow(2025, operating_cashflow=12_000_000_000.0),
    ]
    return FinancialReport(
        ok=True,
        secid=SecID(MarketType.SH, "600001"),
        name="示例周期股",
        industry=CompanyType.CYCLICAL,
        unit="CNY",
        num_rows=len(summary) + len(cashflow),
        summary=summary,
        income=[],
        balance=[],
        cashflow=cashflow,
    )


def _dividends() -> list[DividendRecord]:
    # Fiscal-year DPS: 2021 0.20, 2022 0.30, 2023 0.20, 2024 0.40, 2025 0.20+0.30=0.50
    # Trailing 12m to 2026-12-31: 2025 annual 0.30 (ex 2026-05-15) + 2026 interim 0.30.
    return [
        _dividend(Date(2021, 12, 31), Date(2022, 5, 20), 2.0),
        _dividend(Date(2022, 12, 31), Date(2023, 5, 20), 3.0),
        _dividend(Date(2023, 12, 31), Date(2024, 5, 20), 2.0),
        _dividend(Date(2024, 12, 31), Date(2025, 5, 20), 4.0),
        _dividend(Date(2025, 6, 30), Date(2025, 10, 30), 2.0),
        _dividend(Date(2025, 12, 31), Date(2026, 5, 15), 3.0),
        _dividend(Date(2026, 6, 30), Date(2026, 8, 19), 3.0),
        _dividend(Date(2026, 9, 30), Date(2026, 12, 1), 9.0, implemented=False),
    ]


def _compute() -> NormalizedEarnings:
    return normalized_earnings.compute_normalized_earnings(
        _financial(),
        _dividends(),
        price=_PRICE,
        market_cap=_MARKET_CAP,
        as_of=_AS_OF,
    )


def test_normalized_earnings_matches_hand_calculation() -> None:
    result = _compute()
    assert result.ok is True
    assert result.status is NormalizedEarningsStatus.WARN
    assert result.normalized_net_profit == pytest.approx(6_200_000_000.0)
    assert result.median_net_profit == pytest.approx(6_000_000_000.0)
    assert result.normalized_eps == pytest.approx(0.62)
    assert result.normalized_pe == pytest.approx(_MARKET_CAP / 6_200_000_000.0)
    assert result.ttm_net_profit == pytest.approx(11_000_000_000.0)
    assert result.ttm_pe == pytest.approx(_MARKET_CAP / 11_000_000_000.0)
    assert result.latest_annual_net_profit == pytest.approx(10_000_000_000.0)
    assert result.latest_annual_eps == pytest.approx(1.0)
    assert result.ttm_eps == pytest.approx(1.1)
    assert result.median_eps == pytest.approx(0.6)
    assert result.median_pe == pytest.approx(_MARKET_CAP / 6_000_000_000.0)
    assert result.low_pe_trap is True

    assert result.historical_payout_ratio == pytest.approx(1.6 / 3.1)
    assert result.adopted_payout_ratio == pytest.approx(1.6 / 3.1)
    assert result.current_dividend_per_share == pytest.approx(0.6)
    assert result.current_dividend_yield == pytest.approx(0.06)
    normalized_dps = 0.62 * (1.6 / 3.1)
    assert result.normalized_dividend_per_share == pytest.approx(normalized_dps)
    assert result.normalized_dividend_yield == pytest.approx(normalized_dps / _PRICE)
    assert result.high_dividend_yield_trap is True

    assert result.cumulative_fcf == pytest.approx(27_000_000_000.0)
    assert result.normalized_fcf == pytest.approx(5_400_000_000.0)
    assert result.normalized_fcf_yield == pytest.approx(0.054)
    assert result.normalized_ocf_to_net_profit == pytest.approx(37.0 / 31.0)

    labels = [scenario.label for scenario in result.scenarios]
    assert "正常化均值" in labels
    assert "TTM 滚动" in labels
    mean_scenario = next(s for s in result.scenarios if s.label == "正常化均值")
    assert mean_scenario.net_profit == pytest.approx(6_200_000_000.0)
    assert mean_scenario.pe == pytest.approx(_MARKET_CAP / 6_200_000_000.0)


def test_payout_override_and_custom_profit_scenarios() -> None:
    result = normalized_earnings.compute_normalized_earnings(
        _financial(),
        _dividends(),
        price=_PRICE,
        market_cap=_MARKET_CAP,
        as_of=_AS_OF,
        payout_ratio=0.5,
        profit_scenarios=[2_000_000_000.0, 5_000_000_000.0],
    )
    assert result.adopted_payout_ratio == pytest.approx(0.5)
    assert result.normalized_dividend_per_share == pytest.approx(0.62 * 0.5)
    custom = [s for s in result.scenarios if s.label.startswith("自定义")]
    assert [s.net_profit for s in custom] == pytest.approx([2_000_000_000.0, 5_000_000_000.0])
    assert custom[0].pe == pytest.approx(_MARKET_CAP / 2_000_000_000.0)
    assert custom[0].dividend_yield == pytest.approx(2_000_000_000.0 / _SHARES * 0.5 / _PRICE)


def test_insufficient_annual_history_returns_not_ok() -> None:
    financial = _financial()
    financial.summary[:] = [
        row for row in financial.summary if row.period and row.period.year >= 2024
    ]
    result = normalized_earnings.compute_normalized_earnings(
        financial,
        _dividends(),
        price=_PRICE,
        market_cap=_MARKET_CAP,
        as_of=_AS_OF,
    )
    assert result.ok is False
    assert result.status is NormalizedEarningsStatus.INSUFFICIENT
    assert result.normalized_net_profit is None
    assert any("至少 3 期" in warning for warning in result.warnings)


def test_rejects_invalid_window_and_payout() -> None:
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            _financial(),
            _dividends(),
            price=_PRICE,
            market_cap=_MARKET_CAP,
            as_of=_AS_OF,
            num_lookback_years=2,
        )
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            _financial(),
            _dividends(),
            price=_PRICE,
            market_cap=_MARKET_CAP,
            as_of=_AS_OF,
            payout_ratio=3.0,
        )


def test_presenter_renders_tables_and_traps() -> None:
    result = normalized_earnings.compute_normalized_earnings(
        _financial(),
        _dividends(),
        price=_PRICE,
        market_cap=_MARKET_CAP,
        as_of=_AS_OF,
        profit_scenarios=[2_000_000_000.0],
    )
    markdown = render_normalized_earnings(result)
    assert "周期股正常化盈利分析" in markdown
    assert "正常化（近 5 年均值）" in markdown
    assert "利润情景敏感性" in markdown
    assert "周期股低 PE 陷阱" in markdown
    assert "高股息率陷阱" in markdown
    assert "自定义 1" in markdown


def test_rejects_non_finite_and_boolean_inputs() -> None:
    financial = _financial()
    dividends = _dividends()
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            financial, dividends, price=float("nan"), market_cap=_MARKET_CAP, as_of=_AS_OF
        )
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            financial, dividends, price=_PRICE, market_cap=float("inf"), as_of=_AS_OF
        )
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            financial,
            dividends,
            price=_PRICE,
            market_cap=_MARKET_CAP,
            as_of=_AS_OF,
            num_lookback_years=cast(int, True),
        )
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            financial,
            dividends,
            price=_PRICE,
            market_cap=_MARKET_CAP,
            as_of=_AS_OF,
            num_lookback_years=11,
        )
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            financial,
            dividends,
            price=_PRICE,
            market_cap=_MARKET_CAP,
            as_of=_AS_OF,
            payout_ratio=float("nan"),
        )
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            financial,
            dividends,
            price=_PRICE,
            market_cap=_MARKET_CAP,
            as_of=_AS_OF,
            profit_scenarios=cast(list[float], [True]),
        )
    with pytest.raises(ValueError):
        normalized_earnings.compute_normalized_earnings(
            financial,
            dividends,
            price=_PRICE,
            market_cap=_MARKET_CAP,
            as_of=_AS_OF,
            profit_scenarios=[float("nan")],
        )


def test_status_ok_invariant() -> None:
    result = _compute()
    with pytest.raises(ValueError, match="ok must be True"):
        replace(result, ok=False)
    with pytest.raises(ValueError, match="ok must be True"):
        replace(result, status=NormalizedEarningsStatus.INSUFFICIENT)


def test_boundary_json_number_semantics() -> None:
    number = TypeAdapter(JsonNumber)
    integer = TypeAdapter(JsonInteger)
    for bad in (True, False, float("nan"), float("inf"), float("-inf"), "0.5", None):
        with pytest.raises(ValidationError):
            number.validate_python(bad)
        with pytest.raises(ValidationError):
            integer.validate_python(bad)
    assert number.validate_python(1) == 1.0
    assert number.validate_python(0.5) == 0.5
    assert integer.validate_python(1) == 1
    assert integer.validate_python(2.0) == 2
    with pytest.raises(ValidationError):
        integer.validate_python(2.5)
