"""Live-hog spot-price aggregation: cache, retry, cooldown and response shape."""

import asyncio
import logging
import random
import time

from golden_duckie.astock_data import commodity
from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.limits import MAX_NUM_HOG_DAYS, check_limit
from golden_duckie.astock_data.models import (
    CommodityKey,
    DateRange,
    HogLatest,
    HogPoint,
    HogPrice,
    HogProduct,
    HogQueryMode,
    HogSpec,
    HogWindow,
)
from golden_duckie.astock_data.sources.sina import FUTURES_SOURCE_NAME as SINA_FUTURES_NAME
from golden_duckie.astock_data.sources.soozhu import (
    HOG_PRODUCTS as _SOOZHU_PRODUCTS,
)
from golden_duckie.astock_data.sources.soozhu import (
    SOURCE_NAME,
    fetch_points,
    open_session,
)
from golden_duckie.core.errors import (
    GoldenDuckieError,
    HostCoolingDownError,
    SourcePayloadError,
    SourceUnavailableError,
)

log = logging.getLogger(__name__)

_HOG_CACHE: dict[str, tuple[float, list[HogPoint]]] = {}
_HOG_CACHE_SECONDS = 600
_HOG_RETRY_DELAYS: tuple[float, ...] = (0.5, 1.5)
_HOG_JITTER_SECONDS = 0.25
_HOG_FAILURES: dict[str, int] = {}
_HOG_COOLDOWN_UNTIL: dict[str, float] = {}
_HOG_LOCKS: dict[str, asyncio.Lock] = {}
_HOG_COOLDOWN_SECONDS = 15.0
_HOG_COOLDOWN_THRESHOLD = 3
_HOG_HOST = "www.soozhu.com"
HOG_PRODUCTS: dict[HogProduct, HogSpec] = {
    **_SOOZHU_PRODUCTS,
    HogProduct.LEAN_FUTURES: HogSpec(
        label="生猪主连（大商所）", unit="元/吨", query_mode=HogQueryMode.PRICE_TREND
    ),
}
_LEAN_FUTURES_SECID = "114.lhm"
_COMMODITY_FALLBACK: dict[HogProduct, tuple[CommodityKey, float]] = {
    HogProduct.CORN: (CommodityKey.CORN, 1 / 1000),
    HogProduct.SOYMEAL: (CommodityKey.SOYMEAL, 1 / 1000),
}
_LONG_SERIES_MIN_POINTS = 60


def _check_hog_cooldown() -> None:
    remaining = _HOG_COOLDOWN_UNTIL.get(_HOG_HOST, 0.0) - time.monotonic()
    if remaining > 0:
        raise HostCoolingDownError(
            f"{_HOG_HOST} is cooling down after recent failures; retry in {remaining:.0f}s."
        )


def _record_hog_failure() -> None:
    failures = _HOG_FAILURES.get(_HOG_HOST, 0) + 1
    _HOG_FAILURES[_HOG_HOST] = failures
    if failures >= _HOG_COOLDOWN_THRESHOLD:
        _HOG_COOLDOWN_UNTIL[_HOG_HOST] = time.monotonic() + _HOG_COOLDOWN_SECONDS


def _record_hog_success() -> None:
    _HOG_FAILURES.pop(_HOG_HOST, None)
    _HOG_COOLDOWN_UNTIL.pop(_HOG_HOST, None)


async def _fetch_rows_with_retries(product: HogProduct) -> list[HogPoint]:
    num_attempts = len(_HOG_RETRY_DELAYS) + 1
    for attempt in range(1, num_attempts + 1):
        try:
            return await fetch_points(product)
        except SourceUnavailableError as exc:
            if attempt >= num_attempts:
                raise SourceUnavailableError(f"{exc} (after {num_attempts} attempts)") from exc
            delay = _HOG_RETRY_DELAYS[attempt - 1] + random.uniform(0.0, _HOG_JITTER_SECONDS)
            log.warning(
                "soozhu.com attempt %d/%d failed (%s); retrying in %.2fs",
                attempt,
                num_attempts,
                exc,
                delay,
            )
            await asyncio.sleep(delay)
    raise AssertionError("unreachable")


def _cache_lock(cache_key: str) -> asyncio.Lock:
    lock = _HOG_LOCKS.get(cache_key)
    if lock is None:
        lock = _HOG_LOCKS[cache_key] = asyncio.Lock()
    return lock


async def _get_rows(product: HogProduct, cache_key: str) -> tuple[list[HogPoint], bool]:
    """Fetch one hog-price series, using fresh or stale cache when appropriate."""
    cached = _HOG_CACHE.get(cache_key)
    if cached is not None and time.monotonic() - cached[0] < _HOG_CACHE_SECONDS:
        return list(cached[1]), False

    async with _cache_lock(cache_key):
        cached = _HOG_CACHE.get(cache_key)
        if cached is not None and time.monotonic() - cached[0] < _HOG_CACHE_SECONDS:
            return list(cached[1]), False
        _check_hog_cooldown()
        try:
            rows = await _fetch_rows_with_retries(product)
        except GoldenDuckieError as exc:
            _record_hog_failure()
            if cached is not None:
                log.warning("soozhu.com unavailable (%s); serving stale cache", exc)
                return list(cached[1]), True
            raise
        _record_hog_success()
        _HOG_CACHE[cache_key] = (time.monotonic(), rows)
        return list(rows), False


async def _get_lean_futures_rows(days: int) -> tuple[list[HogPoint], bool]:
    from datetime import datetime as DateTime

    from golden_duckie.astock_data.kline import get_series
    from golden_duckie.core.types import Adjust, Period

    result = await get_series(
        parse_secid(_LEAN_FUTURES_SECID),
        Period.DAILY,
        limit=max(days, 60),
        adjust=Adjust.NONE,
    )
    rows: list[HogPoint] = []
    for bar in result.bars:
        if bar.close is None:
            continue
        day = bar.timestamp.date() if isinstance(bar.timestamp, DateTime) else bar.timestamp
        rows.append(HogPoint(date=day, price=round(bar.close, 2)))
    return rows, False


async def _get_long_commodity_rows(product: HogProduct, stale: bool) -> tuple[list[HogPoint], bool]:
    key, scale = _COMMODITY_FALLBACK[product]
    try:
        series = await commodity.fetch_series(key)
    except GoldenDuckieError as exc:
        log.warning("commodity fallback unavailable for %s: %s", product.value, exc)
        return [], stale
    rows = [
        HogPoint(date=point.date, price=round(point.price * scale, 4)) for point in series.points
    ]
    return rows, stale or series.stale


async def get_price(
    product: HogProduct = HogProduct.NATIONAL,
    days: int = 90,
) -> HogPrice:
    """Hog-chain spot prices with 1/5/20-day changes."""
    product = HogProduct(product)
    product_spec = HOG_PRODUCTS[product]
    days = check_limit(days, MAX_NUM_HOG_DAYS, "days")

    if product is HogProduct.LEAN_FUTURES:
        rows, stale = await _get_lean_futures_rows(days)
    else:
        try:
            rows, stale = await _get_rows(product, product.value)
        except GoldenDuckieError as exc:
            if product not in _COMMODITY_FALLBACK:
                raise
            log.warning(
                "hog price source unavailable for %s (%s); trying commodity fallback",
                product.value,
                exc,
            )
            rows, stale = [], False
        if product in _COMMODITY_FALLBACK and len(rows) < _LONG_SERIES_MIN_POINTS:
            fallback_rows, stale = await _get_long_commodity_rows(product, stale)
            if fallback_rows:
                rows = fallback_rows
    if not rows:
        raise SourcePayloadError(f"no hog-price history returned for product {product.value!r}.")

    window = rows[-days:]
    latest = window[-1]
    previous = window[-2] if len(window) > 1 else None
    change = round(latest.price - previous.price, 2) if previous is not None else None
    change_ratio = (
        round(latest.price / previous.price - 1, 4)
        if previous is not None and previous.price
        else None
    )

    changes: dict[str, float] = {}
    for label, offset in (("1d", 1), ("5d", 5), ("20d", 20)):
        if len(rows) > offset:
            base = rows[-1 - offset].price
            if base:
                changes[label] = round(latest.price / base - 1, 4)

    low = min(window, key=lambda row: row.price)
    high = max(window, key=lambda row: row.price)

    source_name = SOURCE_NAME
    if product is HogProduct.LEAN_FUTURES:
        source_name = f"{SINA_FUTURES_NAME} · 生猪主连"
    elif product in _COMMODITY_FALLBACK and len(rows) >= _LONG_SERIES_MIN_POINTS:
        source_name = f"{commodity.SOURCE_NAME}（元/公斤换算）"
    return HogPrice(
        ok=True,
        source=source_name,
        product=product,
        label=product_spec.label,
        unit=product_spec.unit,
        num_points=len(window),
        num_points_available=len(rows),
        period=DateRange(
            start_date=window[0].date,
            end_date=latest.date,
        ),
        latest=HogLatest(
            date=latest.date,
            price=latest.price,
            change=change,
            change_ratio=change_ratio,
        ),
        changes=changes,
        window=HogWindow(
            low=low.price,
            low_date=low.date,
            high=high.price,
            high_date=high.date,
        ),
        points=window,
        stale=stale,
    )


__all__ = ["HOG_PRODUCTS", "get_price", "open_session"]
