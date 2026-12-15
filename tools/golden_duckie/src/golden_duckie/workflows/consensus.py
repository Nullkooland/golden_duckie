"""Workflow layer for research-forecast aggregation and consensus validation."""

import asyncio
from datetime import date as Date

from golden_duckie.astock_analysis import consensus_validation
from golden_duckie.astock_analysis.presenters.consensus import (
    render_forecast_comparison,
    render_research_forecast_aggregate,
)
from golden_duckie.astock_analysis.presenters.responses import (
    ForecastComparisonView,
    ResearchForecastAggregateView,
)
from golden_duckie.astock_data.analysis_inputs import fetch_quote_or_none
from golden_duckie.astock_data.limits import MAX_NUM_RESEARCH_REPORTS
from golden_duckie.astock_data.stock.financials import get_report
from golden_duckie.astock_data.stock.research_reports import (
    get_consensus_forecast,
    get_reports,
)
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.parse import get_date_cn
from golden_duckie.core.types import SecID
from golden_duckie.core.views import build_view


async def aggregate_research_forecasts(
    secid: SecID,
    *,
    as_of: Date | None = None,
    num_lookback_months: int = 6,
) -> ResearchForecastAggregateView:
    """Aggregate research-report forecasts on a fixed date window."""
    effective_as_of = as_of or get_date_cn()
    reports = await get_reports(secid, MAX_NUM_RESEARCH_REPORTS, 0)
    result = await asyncio.to_thread(
        consensus_validation.aggregate_forecasts,
        secid,
        reports.name,
        reports.reports,
        as_of=effective_as_of,
        num_lookback_months=num_lookback_months,
        has_more=reports.has_more,
    )
    return build_view(
        ResearchForecastAggregateView,
        result,
        markdown=render_research_forecast_aggregate(result),
    )


async def compare_consensus_forecasts(
    secid: SecID,
    *,
    num_lookback_months: int | None = None,
) -> ForecastComparisonView:
    """Cross-validate consensus sources against local financial data."""
    try:
        async with asyncio.TaskGroup() as task_group:
            primary_task = task_group.create_task(get_consensus_forecast(secid))
            secondary_reports_task = task_group.create_task(
                get_reports(secid, MAX_NUM_RESEARCH_REPORTS, 0)
            )
            financial_task = task_group.create_task(get_report(secid, 12))
            quote_task = task_group.create_task(fetch_quote_or_none(secid))
    except* Exception as error_group:
        raise_first_exception(error_group)
    primary = primary_task.result()
    reports = secondary_reports_task.result()
    financial = financial_task.result()
    quote = quote_task.result()
    effective_as_of = primary.as_of or get_date_cn()
    months = (
        num_lookback_months
        or primary.num_lookback_months
        or consensus_validation.DEFAULT_LOOKBACK_MONTHS
    )
    aggregate = await asyncio.to_thread(
        consensus_validation.aggregate_forecasts,
        secid,
        primary.name or reports.name or financial.name,
        reports.reports,
        as_of=effective_as_of,
        num_lookback_months=months,
        has_more=reports.has_more,
    )
    price = (
        quote.price if quote is not None and quote.price is not None and quote.price > 0 else None
    )
    result = await asyncio.to_thread(
        consensus_validation.compare_forecasts,
        secid,
        primary.name or reports.name or financial.name,
        primary,
        aggregate,
        price=price,
        price_as_of=quote.as_of if price is not None and quote is not None else None,
        summary_rows=financial.summary,
    )
    return build_view(
        ForecastComparisonView,
        result,
        markdown=render_forecast_comparison(result),
    )


__all__ = ["aggregate_research_forecasts", "compare_consensus_forecasts"]
