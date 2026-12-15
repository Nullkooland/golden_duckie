"""Spot commodity benchmark price aggregation."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

from golden_duckie.astock_data.limits import MAX_NUM_COMMODITY_DAYS, SNAPSHOT_CACHE_TTL_SECONDS
from golden_duckie.astock_data.models import (
    CommodityKey,
    CommodityPoint,
    CommodityPrice,
    CommodityPrices,
    CommoditySeries,
)
from golden_duckie.astock_data.sources import shengyishe
from golden_duckie.astock_data.storage import commodity as commodity_storage
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError, SourcePayloadError
from golden_duckie.core.parse import get_now_cn

log = logging.getLogger(__name__)

SOURCE_NAME = shengyishe.SOURCE_LABEL
_CACHE_SECONDS = 1800.0
_CACHE: dict[str, tuple[float, list[CommodityPoint]]] = {}
_CACHE_LOCKS: dict[str, asyncio.Lock] = {}
_NOTE = shengyishe.SERIES_NOTE


@dataclass(frozen=True, slots=True)
class _CommoditySpec:
    label: str
    unit: str


COMMODITIES: dict[CommodityKey, _CommoditySpec] = {
    CommodityKey.SULFUR: _CommoditySpec("硫磺", "元/吨"),
    CommodityKey.UREA: _CommoditySpec("尿素", "元/吨"),
    CommodityKey.MAP: _CommoditySpec("磷酸一铵", "元/吨"),
    CommodityKey.DAP: _CommoditySpec("磷酸氢二铵", "元/吨"),
    CommodityKey.THERMAL_COAL: _CommoditySpec("动力煤", "元/吨"),
    CommodityKey.COKING_COAL: _CommoditySpec("炼焦煤", "元/吨"),
    CommodityKey.HOG: _CommoditySpec("生猪", "元/公斤"),
    CommodityKey.CORN: _CommoditySpec("玉米", "元/吨"),
    CommodityKey.SOYMEAL: _CommoditySpec("豆粕", "元/吨"),
    CommodityKey.COPPER: _CommoditySpec("铜", "元/吨"),
    CommodityKey.ALUMINUM: _CommoditySpec("铝", "元/吨"),
    CommodityKey.ZINC: _CommoditySpec("锌", "元/吨"),
    CommodityKey.GERMANIUM: _CommoditySpec("锗", "元/千克"),
    CommodityKey.STYRENE: _CommoditySpec("苯乙烯", "元/吨"),
    CommodityKey.ETHYLENE_GLYCOL: _CommoditySpec("乙二醇", "元/吨"),
    CommodityKey.PROPYLENE: _CommoditySpec("丙烯", "元/吨"),
    CommodityKey.METHANOL: _CommoditySpec("甲醇", "元/吨"),
    CommodityKey.YELLOW_PHOSPHORUS: _CommoditySpec("黄磷", "元/吨"),
    CommodityKey.PHOSPHORIC_ACID: _CommoditySpec("磷酸", "元/吨"),
    CommodityKey.LDPE: _CommoditySpec("LDPE", "元/吨"),
    CommodityKey.HDPE: _CommoditySpec("HDPE", "元/吨"),
    CommodityKey.LLDPE: _CommoditySpec("LLDPE", "元/吨"),
    CommodityKey.PP_RAWN: _CommoditySpec("PP(拉丝)", "元/吨"),
    CommodityKey.PP_FIBER: _CommoditySpec("PP(纤维)", "元/吨"),
}


def _merge_points(
    cached: list[CommodityPoint], fresh: list[CommodityPoint]
) -> list[CommodityPoint]:
    merged = {point.date: point for point in cached}
    for point in fresh:
        merged[point.date] = point
    return [merged[day] for day in sorted(merged)]


def _cache_lock(cache_key: str) -> asyncio.Lock:
    lock = _CACHE_LOCKS.get(cache_key)
    if lock is None:
        lock = _CACHE_LOCKS[cache_key] = asyncio.Lock()
    return lock


async def fetch_series(commodity: CommodityKey) -> CommoditySeries:
    """Return cached/fresh daily points for one commodity key.

    Fresh in-memory rows are used first; otherwise the local Parquet series
    (storage.commodity, TTL from settings) is reused and merged with newly
    fetched points so the 92-day upstream window accumulates into a longer
    local history over repeated refreshes. Stale local rows are returned with
    ``stale=True`` and a warning if the upstream fetch fails.
    """
    key = CommodityKey(commodity)
    cache_key = key.value
    cached = _CACHE.get(cache_key)
    if cached is not None and time.monotonic() - cached[0] < _CACHE_SECONDS:
        return CommoditySeries(points=list(cached[1]))
    async with _cache_lock(cache_key):
        cached = _CACHE.get(cache_key)
        if cached is not None and time.monotonic() - cached[0] < _CACHE_SECONDS:
            return CommoditySeries(points=list(cached[1]))
        ttl = SNAPSHOT_CACHE_TTL_SECONDS
        cached_points, meta = await asyncio.gather(
            asyncio.to_thread(commodity_storage.load_series, cache_key),
            asyncio.to_thread(commodity_storage.load_meta, cache_key),
        )
        if (
            cached_points
            and meta is not None
            and meta.updated_at is not None
            and (get_now_cn() - meta.updated_at).total_seconds() <= ttl
        ):
            _CACHE[cache_key] = (time.monotonic(), cached_points)
            return CommoditySeries(points=list(cached_points))
        try:
            points, _title = await shengyishe.fetch_points(key)
        except GoldenDuckieError as exc:
            if cached_points:
                log.warning(
                    "commodity source unavailable for %s (%s); using stale local series",
                    cache_key,
                    exc,
                )
                return CommoditySeries(
                    points=list(cached_points),
                    stale=True,
                    warning="使用本地缓存，数据可能滞后",
                )
            raise
        merged = _merge_points(cached_points, points)
        if ttl > 0:
            await asyncio.to_thread(
                commodity_storage.store_series,
                cache_key,
                merged,
                source=shengyishe.SOURCE_NAME,
            )
        _CACHE[cache_key] = (time.monotonic(), merged)
        return CommoditySeries(points=list(merged))


def _changes(rows: list[CommodityPoint], latest_price: float) -> dict[str, float]:
    changes: dict[str, float] = {}
    for label, offset in (("1d", 1), ("5d", 5), ("20d", 20)):
        if len(rows) > offset:
            base = rows[-1 - offset].price
            if base:
                changes[label] = round(latest_price / base - 1, 4)
    return changes


def _quote_from_rows(
    key: CommodityKey,
    series: CommoditySeries,
    days: int,
) -> CommodityPrice:
    spec = COMMODITIES[key]
    rows = series.points
    window = rows[-days:]
    latest = window[-1]
    previous = window[-2] if len(window) > 1 else None
    change = round(latest.price - previous.price, 2) if previous is not None else None
    change_ratio = (
        round(latest.price / previous.price - 1, 4)
        if previous is not None and previous.price
        else None
    )
    note = f"{_NOTE}；{series.warning}" if series.warning != "" else _NOTE
    return CommodityPrice(
        commodity=key.value,
        label=spec.label,
        unit=spec.unit,
        source=SOURCE_NAME,
        num_points=len(window),
        num_points_available=len(rows),
        period_start=window[0].date,
        period_end=latest.date,
        latest_price=latest.price,
        change=change,
        change_ratio=change_ratio,
        changes=_changes(rows, latest.price),
        window_low=min(point.price for point in window),
        window_high=max(point.price for point in window),
        points=window,
        note=note,
        stale=series.stale,
    )


async def get_prices(
    commodity_keys: list[CommodityKey] | None = None,
    days: int = 90,
) -> CommodityPrices:
    """Latest benchmark price, 1/5/20-day changes and daily history."""
    if not 1 <= days <= MAX_NUM_COMMODITY_DAYS:
        raise InvalidInputError(f"days must be between 1 and {MAX_NUM_COMMODITY_DAYS}.")
    raw_keys = commodity_keys if commodity_keys is not None else list(COMMODITIES)
    keys: list[CommodityKey] = []
    for key in raw_keys:
        try:
            converted = CommodityKey(key)
        except ValueError as exc:
            raise InvalidInputError(f"unknown commodity key {key!r}.") from exc
        if converted not in keys:
            keys.append(converted)

    async def fetch_one(
        key: CommodityKey,
    ) -> tuple[CommodityKey, CommoditySeries | None, str | None]:
        try:
            return key, await fetch_series(key), None
        except GoldenDuckieError as exc:
            return key, None, str(exc)

    try:
        async with asyncio.TaskGroup() as task_group:
            tasks = [task_group.create_task(fetch_one(key)) for key in keys]
    except* Exception as error_group:
        raise_first_exception(error_group)
    quotes: list[CommodityPrice] = []
    errors: list[str] = []
    for task in tasks:
        key, series, error = task.result()
        if series is None:
            message = error or "unknown error"
            log.warning("commodity benchmark unavailable for %s: %s", key.value, message)
            errors.append(f"{key.value}: {message}")
            continue
        quotes.append(_quote_from_rows(key, series, days))
    if not quotes:
        detail = "; ".join(errors) or "no commodity series returned"
        raise SourcePayloadError(f"no commodity benchmark prices available: {detail}.")
    notes: list[str] = []
    if len(quotes) != len(keys):
        notes.append(f"失败：{'; '.join(errors)}")
    stale_keys = [quote.label for quote in quotes if quote.stale]
    if stale_keys:
        notes.append(f"使用本地缓存：{'、'.join(stale_keys)}")
    return CommodityPrices(
        ok=True,
        source=SOURCE_NAME,
        num_quotes=len(quotes),
        quotes=quotes,
        note=f"{_NOTE} {'；'.join(notes)}" if notes else _NOTE,
        stale=bool(stale_keys),
    )


__all__ = ["COMMODITIES", "SOURCE_NAME", "fetch_series", "get_prices"]
