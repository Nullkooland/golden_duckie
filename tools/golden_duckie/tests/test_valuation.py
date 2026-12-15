"""Valuation arithmetic: market-cap checks, cross-source and scenarios."""

import pytest

from golden_duckie.astock_analysis import arithmetic, stock_valuation
from golden_duckie.astock_analysis.models import CrossSource


def test_verify_market_cap_status_thresholds() -> None:
    ok = stock_valuation.verify_market_cap(10.0, 100.0, 1000.0)
    assert ok.status == "ok"
    assert ok.deviation == 0.0
    assert ok.calculated_market_cap == 1000.0

    warn = stock_valuation.verify_market_cap(10.0, 100.0, 1040.0)
    assert warn.status == "warn"
    assert warn.deviation == pytest.approx(3.85e-2, abs=1e-4)

    error = stock_valuation.verify_market_cap(10.0, 100.0, 900.0)
    assert error.status == "error"
    assert error.ok is False

    zero = stock_valuation.verify_market_cap(10.0, 100.0, 0.0)
    assert zero.status == "error"
    assert zero.deviation is None


def test_verify_valuation_computes_ratios() -> None:
    result = stock_valuation.verify_ratios(
        10.0,
        eps=2.0,
        bvps=5.0,
        fcf_per_share=1.5,
        dividend_per_share=0.5,
    )
    assert result.pe_ttm == 5.0
    assert result.earnings_yield == 0.20
    assert result.pb == 2.0
    assert result.roe == 0.40
    assert result.p_fcf == 6.67
    assert result.fcf_yield == 0.15
    assert result.dividend_yield == 5e-2


def test_verify_valuation_handles_missing_and_zero_eps() -> None:
    result = stock_valuation.verify_ratios(10.0, eps=0.0, bvps=5.0)
    assert result.pe_ttm is None
    assert result.earnings_yield is None
    assert result.pb == 2.0
    assert result.roe == 0.0


def test_cross_validate_uses_median_and_tolerance() -> None:
    result = stock_valuation.cross_validate_field(
        "营业收入",
        [
            CrossSource(source="年报", value=100.0),
            CrossSource(source="东方财富", value=102.0),
            CrossSource(source="巨潮", value=100.0),
        ],
        unit="亿元",
        tolerance=1e-2,
    )
    assert result.consensus == 100.0
    assert result.all_consistent is False
    assert result.checks[1].deviation == 2e-2
    assert result.checks[1].status == "warn"

    relaxed = stock_valuation.cross_validate_field(
        "营业收入",
        [
            CrossSource(source="年报", value=100.0),
            CrossSource(source="东方财富", value=102.0),
            CrossSource(source="巨潮", value=100.0),
        ],
        tolerance=2.5e-2,
    )
    assert relaxed.all_consistent is True


def test_cross_validate_rejects_duplicate_source() -> None:
    with pytest.raises(ValueError):
        stock_valuation.cross_validate_field(
            "利润",
            [CrossSource(source="a", value=1.0), CrossSource(source="a", value=1.0)],
        )


def test_three_scenario_valuation_math() -> None:
    result = stock_valuation.compute_scenarios(
        10.0,
        1.0,
        growth_rates=[0.2, 0.0, -0.1],
        exit_pes=[20.0, 10.0, 8.0],
        num_years=1,
    )
    prices = [row.target_price for row in result.scenarios]
    upsides = [row.upside for row in result.scenarios]
    assert prices == [24.0, 10.0, 7.2]
    assert upsides == [1.4, 0.0, -0.28]


def test_three_scenario_requires_three_inputs() -> None:
    with pytest.raises(ValueError):
        stock_valuation.compute_scenarios(10.0, 1.0, [0.1, 0.0], [20.0, 10.0, 5.0])


def test_calculate_exact_and_reject_code() -> None:
    result = arithmetic.eval_arithmetic_expr("(1.25 * 4) / 3")
    assert result.value_text == "1.66666666666667"
    assert arithmetic.eval_arithmetic_expr("2 + 3 * 4").value == 14.0

    with pytest.raises(ValueError):
        arithmetic.eval_arithmetic_expr("__import__('os').system('true')")
    with pytest.raises(ValueError):
        arithmetic.eval_arithmetic_expr("1 / 0")


def test_terminal_value_gordon_math() -> None:
    result = stock_valuation.compute_terminal_value(
        eps=2.86, roic=0.15, growth=2e-2, discount_rate=8e-2, price=29.62
    )
    assert result.ok is True
    assert result.status == "ok"
    # payout = 1 - 0.02/0.15 = 0.8667; spread = 0.06; pe = 14.4444
    assert result.pe == pytest.approx(14.4444, abs=1e-4)
    assert result.retention == pytest.approx(0.133333, abs=1e-6)
    assert result.payout == pytest.approx(0.866667, abs=1e-6)
    assert result.spread == pytest.approx(6e-2, abs=1e-6)
    assert result.value_per_share == pytest.approx(41.31, abs=1e-2)
    assert result.upside == pytest.approx(0.3947, abs=1e-4)


def test_terminal_value_flags_narrow_spread_and_invalid() -> None:
    narrow = stock_valuation.compute_terminal_value(
        eps=1.0, roic=0.15, growth=2e-2, discount_rate=6e-2
    )
    assert narrow.ok is True
    assert narrow.status == "warn"
    assert narrow.pe == pytest.approx(21.6667, abs=1e-4)

    bad_spread = stock_valuation.compute_terminal_value(
        eps=1.0, roic=0.15, growth=6e-2, discount_rate=5e-2
    )
    assert bad_spread.ok is False
    assert bad_spread.status == "invalid"
    assert bad_spread.pe is None

    bad_roic = stock_valuation.compute_terminal_value(
        eps=1.0, roic=3e-2, growth=4e-2, discount_rate=8e-2
    )
    assert bad_roic.ok is False
    assert bad_roic.status == "invalid"

    zero_eps = stock_valuation.compute_terminal_value(
        eps=0.0, roic=0.15, growth=2e-2, discount_rate=8e-2
    )
    assert zero_eps.ok is False
    assert zero_eps.status == "invalid"


def test_implied_expectations_reverse_math() -> None:
    result = stock_valuation.compute_implied_expectations(
        price=20.0,
        eps=1.0,
        discount_rate=8e-2,
        roic=0.20,
        num_years=3,
        explicit_growth=0.10,
        exit_pe=15.0,
    )
    assert result.ok is True
    assert result.current_pe == 20.0
    # g = 0.20 * (1 - 20*0.08) / (1 - 20*0.20) = 0.04
    assert result.perpetual_growth_status == "ok"
    assert result.implied_perpetual_growth == pytest.approx(4e-2, abs=1e-4)
    # implied exit PE = 20 / (1.1^3) = 15.0263
    assert result.implied_exit_pe == pytest.approx(15.0263, abs=1e-4)
    # implied EPS CAGR = (20 / 15)^(1/3) - 1 = 10.0642%
    assert result.implied_eps_cagr == pytest.approx(0.100642, abs=1e-4)


def test_implied_expectations_edge_statuses() -> None:
    negative = stock_valuation.compute_implied_expectations(
        price=8.0, eps=1.0, discount_rate=8e-2, roic=0.20
    )
    assert negative.perpetual_growth_status == "negative"
    assert negative.implied_perpetual_growth is not None
    assert negative.implied_perpetual_growth < 0

    no_eps = stock_valuation.compute_implied_expectations(
        price=10.0, eps=0.0, discount_rate=8e-2, roic=0.20
    )
    assert no_eps.ok is False
    assert no_eps.current_pe is None

    without_roic = stock_valuation.compute_implied_expectations(
        price=20.0, eps=1.0, discount_rate=8e-2, explicit_growth=0.10, exit_pe=15.0, num_years=3
    )
    assert without_roic.ok is True
    assert without_roic.perpetual_growth_status == "not_computed"
    assert without_roic.implied_exit_pe == pytest.approx(15.0263, abs=1e-4)
    assert without_roic.implied_eps_cagr == pytest.approx(0.100642, abs=1e-4)

    with pytest.raises(ValueError):
        stock_valuation.compute_implied_expectations(
            price=10.0, eps=1.0, discount_rate=8e-2, roic=0.20, num_years=0
        )
