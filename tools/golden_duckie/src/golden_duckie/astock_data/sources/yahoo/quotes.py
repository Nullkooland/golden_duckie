"""Yahoo Finance real-time quote adapter."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.core.errors import GoldenDuckieError, HostCoolingDownError
from golden_duckie.core.http import fail_fast
from golden_duckie.core.parse import get_as_of, parse_float
from golden_duckie.core.types import Adjust, Period, SecID

from .common import (
    SOURCE_KEY,
    _Bar,
    _check_blocked,
    _fetch_chart,
    format_secid_symbol,
)
from .kline import _extract_bars

log = logging.getLogger(__name__)


def _quote_from_chart(
    secid: SecID,
    meta: dict[str, Any],
    bars: list[_Bar],
    is_a_share: bool,
) -> QuotePayload:
    price = parse_float(meta.get("regularMarketPrice"))
    if price is None and bars:
        price = bars[-1].close
    prev_close = parse_float(meta.get("previousClose"))
    if prev_close is None:
        if len(bars) >= 2:
            prev_close = bars[-2].close
        elif bars:
            prev_close = parse_float(meta.get("chartPreviousClose"))
    last = bars[-1] if bars else None
    change = round(price - prev_close, 4) if price is not None and prev_close is not None else None
    change_ratio = (
        round(change / prev_close, 4)
        if change is not None and prev_close is not None and prev_close != 0
        else None
    )
    high = last.high if last is not None else None
    low = last.low if last is not None else None
    amplitude = (
        round((high - low) / prev_close, 4)
        if high is not None and low is not None and prev_close is not None and prev_close != 0
        else None
    )
    volume = last.volume if last is not None else None
    volume_lots = int(volume / 100) if volume is not None and is_a_share else volume
    return QuotePayload(
        symbol_code=secid.code,
        name=meta.get("shortName") or meta.get("longName"),
        price=price,
        change=change,
        change_ratio=change_ratio,
        open=last.open if last is not None else None,
        high=high,
        low=low,
        prev_close=prev_close,
        limit_up=None,
        limit_down=None,
        avg_price=None,
        volume_lots=volume_lots,
        amount=None,
        turnover_rate=None,
        amplitude=amplitude,
        volume_ratio=None,
        pe=None,
        pe_ttm=None,
        pb=None,
        total_market_cap=None,
        float_market_cap=None,
        as_of=get_as_of(meta.get("regularMarketTime")),
        source=SOURCE_KEY,
    )


async def fetch_quote(secid: SecID) -> QuotePayload | None:
    """Live snapshot from one chart request, or None when uncovered."""
    symbol = format_secid_symbol(secid)
    if symbol is None:
        return None
    meta, result = await _fetch_chart(symbol, Period.DAILY, 10)
    bars = _extract_bars(result, Period.DAILY, Adjust.NONE)
    is_a_share = symbol.endswith((".SS", ".SZ", ".BJ"))
    return _quote_from_chart(secid, meta, bars, is_a_share)


async def fetch_quotes(secids: Sequence[SecID]) -> dict[SecID, QuotePayload]:
    """Best-effort batch quotes: one chart request per covered secid.

    Yahoo's batch ``/v7/finance/quote`` route needs a cookie and crumb; the
    chart route does not, so this trades one request per instrument for no
    session state. The loop is sequential on purpose: the per-host throttle
    serializes requests anyway, and a sequential loop sees the circuit breaker
    open on the first 403/429 instead of firing the whole batch at once.
    """
    covered = [secid for secid in dict.fromkeys(secids) if format_secid_symbol(secid) is not None]
    if not covered:
        return {}
    try:
        _check_blocked()
    except HostCoolingDownError as exc:
        log.info("Yahoo Finance skipped: %s", exc)
        return {}

    quotes: dict[SecID, QuotePayload] = {}
    for secid in covered:
        try:
            with fail_fast():
                quote = await fetch_quote(secid)
        except GoldenDuckieError as exc:
            log.warning("Yahoo quote unavailable for %s: %s", secid, exc)
            continue
        if quote is not None:
            quotes[secid] = quote
    return quotes


__all__ = [
    "fetch_quote",
    "fetch_quotes",
]
