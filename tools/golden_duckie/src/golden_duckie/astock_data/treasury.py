"""China treasury yield aggregation: local storage cache + source fallback.

EastMoney is the primary source (including 2Y); ChinaBond's official history is
an independent fallback. Server-facing functions are ``get_*``. The local
Parquet storage layer handles persistence and range reads.
"""

import asyncio
import logging
from datetime import date as Date

from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.limits import SNAPSHOT_CACHE_TTL_SECONDS
from golden_duckie.astock_data.models import (
    TreasuryYield,
    TreasuryYieldHistory,
    TreasuryYieldPoint,
)
from golden_duckie.astock_data.presenters.responses import TreasuryYieldHistoryView
from golden_duckie.astock_data.presenters.treasury import render_treasury_yield_history
from golden_duckie.astock_data.sources import china_bond, east_money
from golden_duckie.astock_data.storage import treasury as treasury_storage
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.views import build_view

log = logging.getLogger(__name__)


async def _fetch_cn_treasury_yield_live() -> TreasuryYield:
    return await run_fallback(
        [
            FallbackSource(
                east_money.SOURCE_KEY,
                east_money.fetch_cn_treasury_yield,
                primary=True,
            ),
            FallbackSource(china_bond.SOURCE_KEY, china_bond.fetch_treasury_yield),
        ],
        context="CN treasury yield",
        build_error=lambda detail: f"CN treasury yield unavailable: {detail}.",
    )


async def get_yield() -> TreasuryYield:
    """Latest CN treasury curve from fresh storage or live fallback sources."""
    ttl_seconds = SNAPSHOT_CACHE_TTL_SECONDS
    if ttl_seconds > 0:
        entries = await asyncio.to_thread(treasury_storage.list_datasets)
        entry = next(
            (item for item in entries if item.identifier == treasury_storage.CURVE_IDENTIFIER),
            None,
        )
        if entry is not None:
            age = (get_now_cn() - entry.updated_at).total_seconds()
            if age <= ttl_seconds:
                stored = await asyncio.to_thread(treasury_storage.load_curve)
                if stored:
                    return stored[-1]
    result = await _fetch_cn_treasury_yield_live()
    if ttl_seconds > 0:
        await asyncio.to_thread(treasury_storage.store_curve, result)
    return result


async def _fetch_history_with_source(
    start_date: Date | None, max_num_pages: int
) -> tuple[list[TreasuryYieldPoint], str]:
    async def fetch_east_money() -> tuple[list[TreasuryYieldPoint], str]:
        points = await east_money.fetch_cn_treasury_yield_history(
            start_date, max_num_pages=max_num_pages
        )
        return points, "east_money"

    async def fetch_china_bond() -> tuple[list[TreasuryYieldPoint], str]:
        points = await china_bond.fetch_yield_history(start_date)
        return points, "china_bond"

    return await run_fallback(
        [
            FallbackSource(east_money.SOURCE_KEY, fetch_east_money, primary=True),
            FallbackSource(china_bond.SOURCE_KEY, fetch_china_bond),
        ],
        context="CN treasury yield history",
        build_error=lambda detail: f"CN treasury yield history unavailable: {detail}.",
    )


async def _get_history_with_source(
    start_date: Date | None, max_num_pages: int
) -> tuple[list[TreasuryYieldPoint], str]:
    ttl_seconds = SNAPSHOT_CACHE_TTL_SECONDS
    if ttl_seconds > 0:
        entries = await asyncio.to_thread(treasury_storage.list_datasets)
        for source in ("east_money", "china_bond"):
            entry = next(
                (item for item in entries if item.identifier == f"yield_history:{source}"),
                None,
            )
            if entry is None:
                continue
            if (
                entry.start_date is not None
                and start_date is not None
                and entry.start_date > start_date
            ):
                continue
            age = (get_now_cn() - entry.updated_at).total_seconds()
            if age > ttl_seconds:
                continue
            points = await asyncio.to_thread(
                treasury_storage.load_history,
                source,
                start_date=start_date,
            )
            if points:
                return points, source
    try:
        points, source = await _fetch_history_with_source(start_date, max_num_pages)
    except GoldenDuckieError as exc:
        log.warning(
            "CN treasury history live sources unavailable (%s); trying stored history",
            exc,
        )
        entries = await asyncio.to_thread(treasury_storage.list_datasets)
        for fallback_source in ("east_money", "china_bond"):
            if not any(item.identifier == f"yield_history:{fallback_source}" for item in entries):
                continue
            points = await asyncio.to_thread(
                treasury_storage.load_history,
                fallback_source,
                start_date=start_date,
            )
            if points:
                return points, fallback_source
        raise
    if ttl_seconds > 0 and points:
        await asyncio.to_thread(
            treasury_storage.store_history,
            source,
            points,
        )
    return points, source


async def get_yield_history(
    start_date: Date | None = None, *, max_num_pages: int = 20
) -> TreasuryYieldHistoryView:
    """Historical CN 10Y yield series plus source metadata."""
    points, source = await _get_history_with_source(start_date, max_num_pages)
    first = points[0] if points else None
    last = points[-1] if points else None
    result = TreasuryYieldHistory(
        ok=True,
        source=source,
        start_date=first.date if first else None,
        end_date=last.date if last else None,
        num_points=len(points),
        points=points,
    )
    return build_view(
        TreasuryYieldHistoryView, result, markdown=render_treasury_yield_history(result)
    )


__all__ = [
    "get_yield",
    "get_yield_history",
]
