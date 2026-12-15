"""Financial data aggregation: storage TTL cache, source fallback and results.

Server-facing entry points are ``get_*``; the aggregation layer decides whether
a fresh item comes from local storage or from upstream sources. Fetched results
are merged back into storage by period; EastMoney F10 falls back to Sina inside
the live path.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace

from golden_duckie.astock_data import stock_docs
from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.limits import (
    MAX_NUM_FINANCIAL_PERIODS,
    SNAPSHOT_CACHE_TTL_SECONDS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    BalanceDetail,
    CompanyProfile,
    EquityStructure,
    FinancialIndicators,
    FinancialReport,
    FinancialSnapshot,
    SegmentRevenue,
)
from golden_duckie.astock_data.sources import east_money, sina
from golden_duckie.astock_data.storage.stock import financials as financial_storage
from golden_duckie.astock_data.storage.stock import segment_revenue as segment_storage
from golden_duckie.astock_data.storage.stock.models import StockDataset
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.types import SecID

log = logging.getLogger(__name__)


def _slice_financial[T](result: T, periods: int) -> T:
    """Return the latest ``periods`` reporting periods from a full result."""
    if isinstance(result, FinancialReport):
        sections = (result.summary, result.income, result.balance, result.cashflow)
        if not any(len(rows) > periods for rows in sections):
            return result
        summary = result.summary[:periods]
        income = result.income[:periods]
        balance = result.balance[:periods]
        cashflow = result.cashflow[:periods]
        return replace(
            result,
            summary=summary,
            income=income,
            balance=balance,
            cashflow=cashflow,
            num_rows=len(summary) + len(income) + len(balance) + len(cashflow),
            has_more=True,
        )
    if isinstance(result, BalanceDetail):
        if len(result.rows) <= periods:
            return result
        rows = result.rows[:periods]
        return replace(result, rows=rows, num_rows=len(rows), has_more=True)
    if isinstance(result, FinancialIndicators):
        if len(result.rows) <= periods:
            return result
        rows = result.rows[:periods]
        return replace(result, rows=rows, num_rows=len(rows), has_more=True)
    return result


async def _get_cached_or_fetch[T: FinancialSnapshot](
    *,
    secid: SecID,
    dataset: StockDataset,
    model_type: type[T],
    periods: int,
    fetcher: Callable[[], Awaitable[T]],
    force_refresh: bool,
) -> T:
    ttl_seconds = SNAPSHOT_CACHE_TTL_SECONDS
    if ttl_seconds > 0 and not force_refresh:
        stored = await asyncio.to_thread(
            financial_storage.load_snapshot,
            secid,
            dataset,
            model_type,
            periods=periods,
        )
        if stored is not None:
            age = (get_now_cn() - stored.entry.updated_at).total_seconds()
            if age <= ttl_seconds:
                log.debug("financial storage hit: %s", stored.entry.identifier)
                return stored.result
    result: T = await fetcher()
    if ttl_seconds > 0:
        await asyncio.to_thread(
            financial_storage.store_snapshot,
            secid,
            dataset,
            result,
        )
    return _slice_financial(result, periods)


async def _fetch_financial_report_live(secid: SecID, periods: int) -> FinancialReport:
    return await run_fallback(
        [
            FallbackSource(
                east_money.SOURCE_KEY,
                lambda: east_money.fetch_financial_report(secid, periods),
                primary=True,
            ),
            FallbackSource(
                sina.SOURCE_KEY,
                lambda: sina.fetch_financial_report(secid, periods),
            ),
        ],
        context=f"financial report {secid}",
        build_error=lambda detail: f"financial report unavailable for {secid!r}: {detail}.",
    )


async def _fetch_balance_detail_live(secid: SecID, periods: int) -> BalanceDetail:
    return await run_fallback(
        [
            FallbackSource(
                east_money.SOURCE_KEY,
                lambda: east_money.fetch_balance_detail(secid, periods),
                primary=True,
            ),
            FallbackSource(
                sina.SOURCE_KEY,
                lambda: sina.fetch_balance_detail(secid, periods),
            ),
        ],
        context=f"balance detail {secid}",
        build_error=lambda detail: f"balance detail unavailable for {secid!r}: {detail}.",
    )


async def get_report(
    secid: SecID,
    periods: int = 8,
    *,
    force_refresh: bool = False,
) -> FinancialReport:
    """Get statements from canonical max-period storage or live F10 -> Sina."""
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    return await _get_cached_or_fetch(
        secid=secid,
        dataset=StockDataset.FINANCIAL_REPORT,
        model_type=FinancialReport,
        periods=periods,
        fetcher=lambda: _fetch_financial_report_live(secid, MAX_NUM_FINANCIAL_PERIODS),
        force_refresh=force_refresh,
    )


async def get_report_with_company_type(
    secid: SecID,
    periods: int = 8,
    *,
    force_refresh: bool = False,
) -> FinancialReport:
    """Fetch a financial report enriched with the local stock document company type."""
    try:
        async with asyncio.TaskGroup() as task_group:
            report_task = task_group.create_task(
                get_report(secid, periods, force_refresh=force_refresh)
            )
            company_task = task_group.create_task(
                asyncio.to_thread(stock_docs.get_company_type, secid)
            )
    except* Exception as error_group:
        raise_first_exception(error_group)
    return replace(report_task.result(), industry=company_task.result())


async def get_balance_detail(
    secid: SecID,
    periods: int = 8,
    *,
    force_refresh: bool = False,
) -> BalanceDetail:
    """Get balance-sheet detail from canonical max-period storage or live F10 -> Sina."""
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    return await _get_cached_or_fetch(
        secid=secid,
        dataset=StockDataset.BALANCE_DETAIL,
        model_type=BalanceDetail,
        periods=periods,
        fetcher=lambda: _fetch_balance_detail_live(secid, MAX_NUM_FINANCIAL_PERIODS),
        force_refresh=force_refresh,
    )


async def get_indicators(
    secid: SecID,
    periods: int = 8,
    *,
    force_refresh: bool = False,
) -> FinancialIndicators:
    """Get EastMoney F10 indicators from canonical max-period storage or live fetch."""
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    return await _get_cached_or_fetch(
        secid=secid,
        dataset=StockDataset.FINANCIAL_INDICATORS,
        model_type=FinancialIndicators,
        periods=periods,
        fetcher=lambda: east_money.fetch_financial_indicators(secid, MAX_NUM_FINANCIAL_PERIODS),
        force_refresh=force_refresh,
    )


async def get_company_profile(secid: SecID) -> CompanyProfile:
    """Company profile and industry classification."""
    return await east_money.fetch_company_profile(secid)


async def get_equity_structure(secid: SecID) -> EquityStructure:
    """Latest total/A/H share-structure row."""
    return await east_money.fetch_equity_structure(secid)


async def get_segment_revenue(
    secid: SecID,
    periods: int = 8,
) -> SegmentRevenue:
    """Main-business revenue/cost/margin breakdown by product, industry and region."""
    periods = check_limit(periods, MAX_NUM_FINANCIAL_PERIODS, "periods")
    ttl = SNAPSHOT_CACHE_TTL_SECONDS
    meta, stored_rows = await asyncio.gather(
        asyncio.to_thread(segment_storage.load_meta, secid),
        asyncio.to_thread(segment_storage.load_segment_revenue, secid),
    )
    cached_periods_raw = meta.extra.get("requested_periods") if meta is not None else None
    cached_periods = int(cached_periods_raw) if isinstance(cached_periods_raw, (int, float)) else 0
    if (
        stored_rows
        and meta is not None
        and meta.updated_at is not None
        and (get_now_cn() - meta.updated_at).total_seconds() <= ttl
        and cached_periods >= periods
    ):
        return SegmentRevenue(
            ok=True,
            secid=secid,
            name=meta.name,
            unit="CNY",
            num_rows=len(stored_rows),
            rows=stored_rows,
            note="主营业务构成（本地 storage）。",
        )
    result = await east_money.fetch_segment_revenue(secid, periods)
    if ttl > 0:
        await asyncio.to_thread(
            segment_storage.store_segment_revenue,
            secid,
            result.rows,
            requested_periods=periods,
            name=result.name,
            source=east_money.SOURCE_NAME,
        )
    return result


__all__ = [
    "get_balance_detail",
    "get_company_profile",
    "get_equity_structure",
    "get_indicators",
    "get_report",
    "get_report_with_company_type",
    "get_segment_revenue",
]
