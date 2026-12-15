"""Fund aggregation: OTC fund NAV (storage + 天天基金) and ETF premium/discount."""

import asyncio
import logging
import re
from dataclasses import replace

from golden_duckie.astock_data.identifiers import ensure_fund_secid
from golden_duckie.astock_data.limits import (
    MAX_NUM_ETFS,
    MAX_NUM_FUND_NAV_DAYS,
    SNAPSHOT_CACHE_TTL_SECONDS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    ETFKind,
    ETFPremiumDiscountRecord,
    ETFPremiumDiscounts,
    ETFSort,
    FundNavPoint,
    FundNavSeries,
    FundNavWindow,
)
from golden_duckie.astock_data.presenters.fund import render_etf_premium_discounts
from golden_duckie.astock_data.presenters.responses import ETFPremiumDiscountsView
from golden_duckie.astock_data.sources import jsl
from golden_duckie.astock_data.sources.east_money.fund import (
    FUND_SOURCE_KEY,
    FUND_SOURCE_NAME,
    fetch_nav_history,
)
from golden_duckie.astock_data.storage import fund as nav_storage
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError, SourcePayloadError
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.types import SecID
from golden_duckie.core.views import build_view

log = logging.getLogger(__name__)
_FUND_ID_PATTERN = re.compile(r"\d{6}")


def _build_nav_series(
    secid: SecID,
    name: str | None,
    history: list[FundNavPoint],
    days: int = 30,
) -> FundNavSeries:
    """Build a windowed FundNavSeries from a full sorted NAV history."""
    if not history:
        raise SourcePayloadError(f"no usable NAV rows for fund {secid.code}.")
    window = history[-days:]
    latest = window[-1]
    changes: dict[str, float] = {}
    for label, offset in (("5d", 5), ("20d", 20), ("60d", 60), ("250d", 250)):
        if len(history) > offset:
            base = history[-1 - offset].nav
            if base:
                changes[label] = round(latest.nav / base - 1, 4)
    low = min(window, key=lambda row: row.nav)
    high = max(window, key=lambda row: row.nav)
    return FundNavSeries(
        ok=True,
        source=FUND_SOURCE_NAME,
        secid=secid,
        name=name,
        unit="元/份",
        num_points=len(window),
        num_points_available=len(history),
        latest=latest,
        changes=changes,
        window=FundNavWindow(
            start_date=window[0].date,
            end_date=latest.date,
            low=low.nav,
            low_date=low.date,
            high=high.nav,
            high_date=high.date,
        ),
        points=window,
    )


def _nav_from_points(
    secid: SecID,
    entry: nav_storage.FundNavStoreEntry,
    points: list[FundNavPoint],
    days: int,
) -> FundNavSeries:
    return _build_nav_series(
        secid,
        entry.name,
        points,
        days,
    )


async def get_nav_series(
    secid: SecID,
    days: int = 30,
    *,
    force_refresh: bool = False,
) -> FundNavSeries:
    """Get OTC fund NAV from fresh local storage or 天天基金."""
    secid = ensure_fund_secid(secid)
    days = check_limit(days, MAX_NUM_FUND_NAV_DAYS, "days")
    ttl_seconds = SNAPSHOT_CACHE_TTL_SECONDS
    entries = await asyncio.to_thread(nav_storage.list_series, secid)
    entry = entries[0] if entries else None
    stored_points: list[FundNavPoint] = []
    if entry is not None and ttl_seconds > 0 and not force_refresh:
        age = (get_now_cn() - entry.updated_at).total_seconds()
        if age <= ttl_seconds:
            stored_points = await asyncio.to_thread(nav_storage.load_points, secid)
            if len(stored_points) >= days:
                return _nav_from_points(secid, entry, stored_points, days)
    if entry is not None and not stored_points:
        stored_points = await asyncio.to_thread(nav_storage.load_points, secid)
    try:
        name, points = await fetch_nav_history(secid)
    except GoldenDuckieError:
        if entry is not None and stored_points:
            log.warning("fund NAV source unavailable for %s; using stored history", secid)
            return replace(_nav_from_points(secid, entry, stored_points, days), stale=True)
        raise
    if ttl_seconds > 0:
        await asyncio.to_thread(
            nav_storage.store_points,
            secid,
            points,
            name=name,
            source=FUND_SOURCE_KEY,
            unit="元/份",
        )
    return _build_nav_series(secid, name, points, days)


def _sort_premium_rows(rows: list[ETFPremiumDiscountRecord], sort_order: ETFSort) -> None:
    if sort_order is ETFSort.FUND_ID:
        rows.sort(key=lambda row: row.fund_id or "")
        return
    if sort_order is ETFSort.DISCOUNT_DESC:
        rows.sort(
            key=lambda row: (
                row.premium_discount is None,
                row.premium_discount if row.premium_discount is not None else 0.0,
            )
        )
        return
    rows.sort(
        key=lambda row: (
            row.premium_discount is None,
            -(row.premium_discount if row.premium_discount is not None else 0.0),
        )
    )


async def get_etf_premium_discounts(
    kind: ETFKind = ETFKind.ETF,
    secid: SecID | None = None,
    sort_order: ETFSort = ETFSort.PREMIUM_DESC,
    limit: int = 20,
) -> ETFPremiumDiscountsView:
    """ETF / QDII premium-discount snapshot with optional fund filter."""
    kind = ETFKind(kind)
    sort_order = ETFSort(sort_order)
    limit = check_limit(limit, MAX_NUM_ETFS)
    target: str | None = None
    if secid is not None:
        target = secid.code
        if _FUND_ID_PATTERN.fullmatch(target) is None:
            raise InvalidInputError(
                f"invalid fund_id {secid!r}: expected a fund secid such as "
                "'1.510300' or '150.000961'."
            )
    payload = await jsl.fetch_premium_discount_list(kind)
    funds = [row for row in payload.funds if target is None or row.fund_id == target]
    _sort_premium_rows(funds, sort_order)
    funds = funds[:limit]
    note = payload.warn or ""
    if secid is not None and not funds:
        note = f"{secid} 不在当前可见列表；游客只能看到前 20 条，设置 JSL_COOKIE 后可查询完整列表。"
    guest = payload.warn is not None and "游客" in payload.warn
    result = ETFPremiumDiscounts(
        ok=True,
        source=jsl.SOURCE_KEY,
        kind=kind,
        guest=guest,
        num_funds_available=payload.num_funds_total,
        num_funds=len(funds),
        funds=funds,
        has_more=(payload.num_funds_total is not None and payload.num_funds_total > len(funds))
        or len(funds) >= limit,
        note=note,
    )
    return build_view(
        ETFPremiumDiscountsView, result, markdown=render_etf_premium_discounts(result)
    )


__all__ = [
    "ensure_fund_secid",
    "get_etf_premium_discounts",
    "get_nav_series",
]
