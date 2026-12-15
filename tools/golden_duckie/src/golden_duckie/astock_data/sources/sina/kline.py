"""Provider module."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import (
    KlineBar,
)
from golden_duckie.core.errors import (
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import normalize_timestamp, parse_float
from golden_duckie.core.types import Adjust, Period, SecID

from .common import (
    _SINA_FUTURES_HOST,
    _SINA_FUTURES_SYMBOLS,
    _SINA_GLOBAL_FUTURES_PATH,
    _SINA_INNER_FUTURES_PATH,
    _SINA_KLINE_HOST,
    _SINA_KLINE_PATH,
    _SINA_PERIOD_SCALE,
    _SINA_REFERER,
)
from .quotes import format_secid_symbol


async def fetch_kline(
    secid: SecID,
    period: Period,
    _adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:

    period = Period(period)
    scale = _SINA_PERIOD_SCALE.get(period)
    if scale is None:
        raise InvalidInputError(
            "Sina supports 5/15/30/60-minute and daily/weekly/monthly bars only."
        )
    symbol = format_secid_symbol(secid)
    if symbol is None:
        raise InvalidInputError(
            f"Sina has no symbol mapping for {secid} (only 0.* Shenzhen and 1.* Shanghai)."
        )

    query = urlencode(
        {
            "symbol": symbol,
            "scale": scale,
            "ma": "no",
            "datalen": str(min(limit, 1023)),
        }
    )
    text = await get_text(
        f"{_SINA_KLINE_HOST}/{_SINA_KLINE_PATH}?{query}",
        referer=_SINA_REFERER,
    )
    try:
        items = json.loads(text)
    except ValueError as exc:
        raise SourcePayloadError(f"Sina returned invalid K-line data for {label!r}.") from exc
    if not isinstance(items, list) or not items:
        raise SourcePayloadError(f"no Sina K-line data for {label!r}.")

    rows: list[KlineBar] = []
    prev: float | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        day = str(item.get("day") or "").strip()
        open_ = parse_float(item.get("open"))
        close = parse_float(item.get("close"))
        high = parse_float(item.get("high"))
        low = parse_float(item.get("low"))
        volume = parse_float(item.get("volume"))
        amount = parse_float(item.get("amount"))
        if not day or open_ is None or close is None or high is None or low is None:
            continue
        change = round(close - prev, 4) if prev is not None else None
        change_ratio = round(close / prev - 1, 6) if prev is not None else None
        amplitude = round((high - low) / prev, 6) if prev is not None else None
        rows.append(
            KlineBar(
                timestamp=normalize_timestamp(day, period),
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=int(volume) if volume is not None else 0,
                amount=amount,
                amplitude=amplitude,
                change_ratio=change_ratio,
                change=change,
                turnover_rate=None,
            )
        )
        prev = close

    if not rows:
        raise SourcePayloadError(f"no usable Sina K-line rows for {label!r}.")
    return {
        "symbol_code": symbol[2:],
        "name": None,
        "bars": rows,
        "source": "sina",
        "estimated_amount": False,
    }


def _parse_jsonp(text: str, label: str) -> list[Any]:
    """Pull the JSON array out of a Sina JSONP/script-wrapped response."""
    start = text.find("(")
    end = text.rfind(")")
    if start == -1 or end <= start:
        raise SourcePayloadError(f"Sina returned no JSONP payload for {label!r}.")
    try:
        items = json.loads(text[start + 1 : end])
    except ValueError as exc:
        raise SourcePayloadError(f"Sina returned invalid K-line data for {label!r}.") from exc
    if not isinstance(items, list) or not items:
        raise SourcePayloadError(f"no Sina K-line data for {label!r}.")
    return items


async def fetch_futures_kline(
    secid: SecID,
    period: Period,
    _adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:
    """Daily bars for spot gold and futures main contracts via Sina.

    Sina exposes two JSONP endpoints for these instruments:
    ``GlobalFuturesService`` for XAU and ``InnerFuturesNewService`` for domestic
    main contracts. Only daily bars are available, and the payload carries no
    amount/turnover figures.
    """

    period = Period(period)
    if period is not Period.DAILY:
        raise InvalidInputError("Sina futures supports daily bars only.")
    entry = _SINA_FUTURES_SYMBOLS.get(secid)
    if entry is None:
        raise InvalidInputError(f"Sina futures has no mapping for {secid}.")
    scope, symbol = entry
    path = _SINA_GLOBAL_FUTURES_PATH if scope == "global" else _SINA_INNER_FUTURES_PATH
    text = await get_text(
        f"{_SINA_FUTURES_HOST}/{path}?symbol={symbol}",
        referer=_SINA_REFERER,
    )
    items = _parse_jsonp(text, label)
    if limit < len(items):
        items = items[-limit:]

    rows: list[KlineBar] = []
    prev: float | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        day = str(item.get("date") or item.get("d") or "").strip()
        open_ = parse_float(item.get("open", item.get("o")))
        close = parse_float(item.get("close", item.get("c")))
        high = parse_float(item.get("high", item.get("h")))
        low = parse_float(item.get("low", item.get("l")))
        volume = parse_float(item.get("volume", item.get("v")))
        raw_settlement = parse_float(item.get("s", item.get("settlement")))
        settlement = raw_settlement if raw_settlement is not None and raw_settlement > 0 else None
        if not day or open_ is None or close is None or high is None or low is None:
            continue
        change = round(close - prev, 4) if prev is not None else None
        change_ratio = round(close / prev - 1, 6) if prev is not None and prev != 0 else None
        amplitude = round((high - low) / prev, 6) if prev is not None and prev != 0 else None
        rows.append(
            KlineBar(
                timestamp=normalize_timestamp(day, period),
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=int(volume) if volume is not None else 0,
                amount=None,
                amplitude=amplitude,
                change_ratio=change_ratio,
                change=change,
                turnover_rate=None,
                settlement=settlement,
            )
        )
        prev = close

    if not rows:
        raise SourcePayloadError(f"no usable Sina futures K-line rows for {label!r}.")
    return {
        # Store the workspace secid code rather than the Sina-specific symbol
        # so the dataset identifier stays stable.
        "symbol_code": secid.code,
        "name": None,
        "bars": rows,
        "source": "sina",
        "estimated_amount": False,
    }
