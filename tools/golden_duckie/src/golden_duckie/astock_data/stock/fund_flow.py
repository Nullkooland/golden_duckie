"""Per-stock daily fund-flow aggregation: local storage TTL + EastMoney."""

import asyncio
import logging

from golden_duckie.astock_data.limits import (
    MAX_NUM_STOCK_FLOW_DAYS,
    SNAPSHOT_CACHE_TTL_SECONDS,
    check_limit,
)
from golden_duckie.astock_data.models import StockFundFlow, StockFundFlowPoint
from golden_duckie.astock_data.sources import east_money
from golden_duckie.astock_data.storage.stock import fund_flow as flow_storage
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.format import format_money
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.types import SecID

log = logging.getLogger(__name__)


def _build_stock_fund_flow(
    secid: SecID,
    entry: flow_storage.StockDataEntry,
    rows: list[StockFundFlowPoint],
    days: int,
) -> StockFundFlow:
    window = rows[-days:]
    total = sum(row.main_net_inflow or 0.0 for row in window)
    return StockFundFlow(
        ok=True,
        secid=secid,
        name=entry.name,
        num_points=len(window),
        main_net_inflow_sum=total,
        main_net_inflow_sum_text=format_money(total),
        points=window,
    )


async def get_flow(
    secid: SecID,
    days: int = 30,
    *,
    force_refresh: bool = False,
) -> StockFundFlow:
    """Get daily stock fund flow from fresh storage or EastMoney."""
    secid.to_stock_code()
    days = check_limit(days, MAX_NUM_STOCK_FLOW_DAYS, "days")
    ttl_seconds = SNAPSHOT_CACHE_TTL_SECONDS
    entries = await asyncio.to_thread(flow_storage.list_entries, secid)
    entry = entries[0] if entries else None
    stored_rows: list[StockFundFlowPoint] = []
    if entry is not None and ttl_seconds > 0 and not force_refresh:
        age = (get_now_cn() - entry.updated_at).total_seconds()
        if age <= ttl_seconds:
            stored_rows = await asyncio.to_thread(flow_storage.load_points, secid)
            if len(stored_rows) >= days:
                return _build_stock_fund_flow(secid, entry, stored_rows, days)
    if entry is not None and not stored_rows:
        stored_rows = await asyncio.to_thread(flow_storage.load_points, secid)
    try:
        result = await east_money.fetch_stock_fund_flow(secid, days)
    except GoldenDuckieError:
        if entry is not None and stored_rows:
            log.warning("stock fund-flow source unavailable for %s; using storage", secid)
            return _build_stock_fund_flow(secid, entry, stored_rows, days)
        raise
    if ttl_seconds > 0 and result.points:
        await asyncio.to_thread(
            flow_storage.store_points,
            secid,
            result.points,
            name=result.name,
            source=east_money.SOURCE_KEY,
        )
    return result


__all__ = ["get_flow"]
