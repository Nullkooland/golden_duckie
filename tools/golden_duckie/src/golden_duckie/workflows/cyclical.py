"""Workflow layer for cyclical-stock analysis (normalized earnings)."""

import asyncio
from collections.abc import Sequence

from golden_duckie.astock_analysis import normalized_earnings
from golden_duckie.astock_analysis.presenters import normalized_earnings as presenter
from golden_duckie.astock_analysis.presenters.responses import NormalizedEarningsView
from golden_duckie.astock_data.analysis_inputs import load_cyclical_inputs
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.types import SecID
from golden_duckie.core.views import build_view


async def compute_normalized_earnings(
    secid: SecID,
    *,
    num_lookback_years: int = 5,
    payout_ratio: float | None = None,
    profit_scenarios: Sequence[float] | None = None,
) -> NormalizedEarningsView:
    inputs = await load_cyclical_inputs(secid)
    quote = inputs.quote
    price = quote.price
    market_cap = quote.total_market_cap
    if price is None or price <= 0 or market_cap is None or market_cap <= 0:
        raise InvalidInputError(
            f"quote for {secid} lacks a positive price or total market cap; "
            "cannot compute normalized earnings"
        )
    reported_shares = next(
        (
            row.share_capital
            for row in inputs.balance.rows
            if row.share_capital is not None and row.share_capital > 0
        ),
        None,
    )
    as_of = quote.as_of.date() if quote.as_of is not None else None
    result = await asyncio.to_thread(
        normalized_earnings.compute_normalized_earnings,
        inputs.financial,
        inputs.dividends,
        price=float(price),
        market_cap=float(market_cap),
        as_of=as_of,
        reported_shares=reported_shares,
        num_lookback_years=num_lookback_years,
        payout_ratio=payout_ratio,
        profit_scenarios=list(profit_scenarios) if profit_scenarios is not None else None,
    )
    return build_view(
        NormalizedEarningsView,
        result,
        markdown=presenter.render_normalized_earnings(result),
    )


__all__ = ["compute_normalized_earnings"]
