"""Workflow layer for pure valuation and arithmetic tools."""

import asyncio
from collections.abc import Callable, Sequence

from golden_duckie.astock_analysis import arithmetic, stock_valuation
from golden_duckie.astock_analysis.models import CrossSource
from golden_duckie.astock_analysis.presenters.arithmetic import render_arithmetic_evaluation
from golden_duckie.astock_analysis.presenters.responses import (
    ArithmeticEvaluationView,
    CrossValidationView,
    ImpliedExpectationsView,
    MarketCapVerificationView,
    ScenarioValuationView,
    TerminalValueView,
    ValuationRatiosVerificationView,
)
from golden_duckie.astock_analysis.presenters.stock_valuation import (
    render_cross_validation,
    render_implied_expectations,
    render_market_cap_verification,
    render_scenario_valuation,
    render_terminal_value,
    render_valuation_ratios,
)
from golden_duckie.core.views import build_view


def _compute_view[ResultT, ViewT](
    view_type: type[ViewT],
    compute: Callable[..., ResultT],
    render: Callable[[ResultT], str],
    *args: object,
) -> ViewT:
    result = compute(*args)
    return build_view(view_type, result, markdown=render(result))


async def compute_terminal_value(
    eps: float,
    roic: float,
    growth: float,
    discount_rate: float,
    price: float | None = None,
    currency: str = "CNY",
) -> TerminalValueView:
    return await asyncio.to_thread(
        _compute_view,
        TerminalValueView,
        stock_valuation.compute_terminal_value,
        render_terminal_value,
        eps,
        roic,
        growth,
        discount_rate,
        price,
        currency,
    )


async def compute_implied_expectations(
    price: float,
    eps: float,
    discount_rate: float,
    roic: float | None = None,
    years: int = 3,
    explicit_growth: float | None = None,
    exit_pe: float | None = None,
    currency: str = "CNY",
) -> ImpliedExpectationsView:
    return await asyncio.to_thread(
        _compute_view,
        ImpliedExpectationsView,
        stock_valuation.compute_implied_expectations,
        render_implied_expectations,
        price,
        eps,
        discount_rate,
        roic,
        years,
        explicit_growth,
        exit_pe,
        currency,
    )


async def verify_market_cap(
    price: float,
    shares: float,
    reported_market_cap: float,
    currency: str = "CNY",
) -> MarketCapVerificationView:
    return await asyncio.to_thread(
        _compute_view,
        MarketCapVerificationView,
        stock_valuation.verify_market_cap,
        render_market_cap_verification,
        price,
        shares,
        reported_market_cap,
        currency,
    )


async def verify_valuation_ratios(
    price: float,
    eps: float | None = None,
    bvps: float | None = None,
    fcf_per_share: float | None = None,
    dividend_per_share: float | None = None,
) -> ValuationRatiosVerificationView:
    return await asyncio.to_thread(
        _compute_view,
        ValuationRatiosVerificationView,
        stock_valuation.verify_ratios,
        render_valuation_ratios,
        price,
        eps,
        bvps,
        fcf_per_share,
        dividend_per_share,
    )


async def cross_validate_field(
    field_name: str,
    sources: Sequence[CrossSource],
    unit: str = "",
    tolerance: float = 1e-2,
) -> CrossValidationView:
    return await asyncio.to_thread(
        _compute_view,
        CrossValidationView,
        stock_valuation.cross_validate_field,
        render_cross_validation,
        field_name,
        list(sources),
        unit,
        tolerance,
    )


async def compute_scenario_valuation(
    price: float,
    eps: float,
    growth_rates: Sequence[float],
    exit_pes: Sequence[float],
    years: int = 3,
    currency: str = "CNY",
) -> ScenarioValuationView:
    return await asyncio.to_thread(
        _compute_view,
        ScenarioValuationView,
        stock_valuation.compute_scenarios,
        render_scenario_valuation,
        price,
        eps,
        list(growth_rates),
        list(exit_pes),
        years,
        currency,
    )


async def eval_arithmetic_expr(expression: str) -> ArithmeticEvaluationView:
    return await asyncio.to_thread(
        _compute_view,
        ArithmeticEvaluationView,
        arithmetic.eval_arithmetic_expr,
        render_arithmetic_evaluation,
        expression,
    )


__all__ = [
    "compute_implied_expectations",
    "compute_scenario_valuation",
    "compute_terminal_value",
    "cross_validate_field",
    "eval_arithmetic_expr",
    "verify_market_cap",
    "verify_valuation_ratios",
]
