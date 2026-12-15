"""Tencent K-line adapter."""

from datetime import date as Date
from datetime import datetime as DateTime
from datetime import timedelta as TimeDelta
from typing import Any

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import KlineBar
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError
from golden_duckie.core.http import get_json
from golden_duckie.core.parse import CN_TZ, normalize_timestamp, parse_float
from golden_duckie.core.types import Adjust, Period, SecID

from .common import (
    _TENCENT_DAYS_PER_BAR,
    _TENCENT_KLINE_HOST,
    _TENCENT_KLINE_PATH,
    _TENCENT_MAX_PAGES,
    _TENCENT_PAGE_SIZE,
    _TENCENT_PERIODS,
    _TENCENT_RAW_KLINE_PATH,
    format_secid_symbol,
)
from .quotes import _get_quote_fields


async def _fetch_tencent_pages(
    symbol: str,
    period: Period,
    tencent_period: str,
    prefix: str,
    limit: int,
) -> tuple[Any, list[list[Any]]]:
    """Collect the requested history, paging backwards because fqkline caps at 640 rows."""
    if limit <= 0 or limit <= _TENCENT_PAGE_SIZE:
        node, raw = await _fetch_tencent_page(
            symbol, tencent_period, prefix, "", "", limit or _TENCENT_PAGE_SIZE
        )
        return node, [raw]

    days = int(_TENCENT_DAYS_PER_BAR[period] * limit) + 30
    start_day = DateTime.now(CN_TZ).date() - TimeDelta(days=days)
    cursor: Date = DateTime.now(CN_TZ).date()
    pages: list[list[Any]] = []
    node: Any = None
    for _ in range(_TENCENT_MAX_PAGES):
        node, raw = await _fetch_tencent_page(
            symbol,
            tencent_period,
            prefix,
            start_day.isoformat(),
            cursor.isoformat(),
            _TENCENT_PAGE_SIZE,
        )
        if not raw:
            break
        pages.append(raw)
        try:
            oldest = Date.fromisoformat(str(raw[0][0])[:10])
        except ValueError:
            break
        if oldest <= start_day or len(raw) < _TENCENT_PAGE_SIZE:
            break
        cursor = oldest - TimeDelta(days=1)
    return node, pages


async def _fetch_tencent_page(
    symbol: str,
    tencent_period: str,
    prefix: str,
    start: str,
    end: str,
    max_num_bars: int,
) -> tuple[Any, list[Any]]:
    path = _TENCENT_KLINE_PATH if prefix else _TENCENT_RAW_KLINE_PATH
    body = await get_json(
        f"{_TENCENT_KLINE_HOST}/{path}",
        {"param": f"{symbol},{tencent_period},{start},{end},{max_num_bars},{prefix}"},
    )
    data = body.get("data")
    node = data.get(symbol) if isinstance(data, dict) else None
    preferred = f"{prefix}{tencent_period}" if prefix else tencent_period
    raw = node.get(preferred) if isinstance(node, dict) else None
    if not raw and isinstance(node, dict):
        if prefix and node.get(tencent_period):
            raise InvalidInputError(
                f"Tencent has no {preferred!r} series for {symbol}; it returned only "
                f"the unadjusted {tencent_period!r} series, so a {prefix} request "
                "cannot be served without silently storing unadjusted prices."
            )
        raw = node.get(tencent_period)
    if not isinstance(raw, list):
        return node, []
    return node, raw


async def fetch_kline(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:

    symbol = format_secid_symbol(secid)
    if symbol is None:
        raise InvalidInputError(
            f"Tencent has no symbol mapping for {secid} (market {int(secid.market)} unsupported)."
        )
    if symbol.startswith("hf_"):
        raise InvalidInputError(
            f"Tencent exposes {secid} as a quote-only futures symbol ({symbol}); "
            "it has no K-line series for it."
        )
    period = Period(period)
    adjust = Adjust(adjust)
    tencent_period = _TENCENT_PERIODS.get(period)
    if tencent_period is None:
        raise InvalidInputError("Tencent supports daily, weekly and monthly only.")
    prefix = {Adjust.NONE: "", Adjust.FORWARD: "qfq", Adjust.BACKWARD: "hfq"}[adjust]
    node, pages = await _fetch_tencent_pages(symbol, period, tencent_period, prefix, limit)
    merged: dict[str, tuple[str, Any, Any, Any, Any, Any]] = {}
    for page in pages:
        for item in page:
            if not isinstance(item, (list, tuple)) or len(item) < 6:
                continue
            merged[str(item[0])[:10]] = (str(item[0]), item[1], item[2], item[3], item[4], item[5])
    if not merged:
        raise SourcePayloadError(f"no Tencent K-line data for {label!r}.")
    raw = [list(merged[key]) for key in sorted(merged)]
    if limit > 0:
        raw = raw[-limit:]

    name: str | None = None
    quote_node = node.get("qt") if isinstance(node, dict) else None
    if isinstance(quote_node, dict):
        quote = quote_node.get(symbol)
        if isinstance(quote, list) and len(quote) > 1:
            name = str(quote[1])
    if name is None:
        quotes = await _get_quote_fields([symbol])
        fields = quotes.get(symbol)
        if fields is not None and len(fields) > 1:
            name = fields[1]

    in_a_share = symbol.startswith(("sh", "sz", "bj"))
    rows: list[KlineBar] = []
    previous_close: float | None = None
    for item in raw:
        if len(item) < 6:
            continue
        day = str(item[0])
        open_ = parse_float(item[1])
        close = parse_float(item[2])
        high = parse_float(item[3])
        low = parse_float(item[4])
        volume = parse_float(item[5])
        if close is None or open_ is None or high is None or low is None:
            continue
        has_prev = previous_close is not None and previous_close != 0
        change = round(close - previous_close, 4) if has_prev else None
        change_ratio = round(close / previous_close - 1, 4) if has_prev else None
        amplitude = round((high - low) / previous_close, 4) if has_prev else None
        amount = (
            round(volume * 100 * ((open_ + close + high + low) / 4), 2)
            if in_a_share and volume is not None and volume != 0
            else None
        )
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
        previous_close = close

    if any(
        value is not None and value <= 0
        for row in rows
        for value in (row.open, row.high, row.low, row.close)
    ):
        raise SourcePayloadError(
            f"Tencent K-line for {label!r} contains non-positive prices; "
            "use unadjusted bars and another adjustment source."
        )

    return {
        "symbol_code": symbol[2:],
        "name": name,
        "bars": rows,
        "source": "tencent",
        "estimated_amount": in_a_share,
    }


__all__ = ["fetch_kline"]
