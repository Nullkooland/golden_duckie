"""Tonghuashun real-time quote adapter."""

from __future__ import annotations

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.core.errors import (
    SourcePayloadError,
)
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import parse_percent_ratio
from golden_duckie.core.types import SecID

from .common import (
    _THS_QUOTE_URL,
    SOURCE_KEY,
    THS_QUOTE_REFERER,
    _parse_jsonp,
    _parse_ths_as_of,
    _positive,
    _quote_number,
    _ths_quote_path,
)


async def fetch_quote(secid: SecID) -> QuotePayload | None:
    """Fetch a real-time quote snapshot from Tonghuashun public JSONP."""
    path = _ths_quote_path(secid)
    if path is None:
        return None
    text = await get_text(
        _THS_QUOTE_URL.format(key=path),
        referer=THS_QUOTE_REFERER,
        encoding="utf-8",
    )
    payload = _parse_jsonp(text)
    items = payload.get("items")
    if not isinstance(items, dict):
        raise SourcePayloadError(f"Tonghuashun quote has no items for {secid}.")
    price = _quote_number(items, "10")
    prev_close = _quote_number(items, "6")
    open_ = _quote_number(items, "7")
    high = _quote_number(items, "8")
    low = _quote_number(items, "9")
    if price is None and prev_close is None:
        raise SourcePayloadError(f"Tonghuashun quote has no usable price for {secid}.")
    change = _quote_number(items, "264648")
    change_ratio = parse_percent_ratio(_quote_number(items, "199112"))
    if change is None and price is not None and prev_close is not None:
        change = round(price - prev_close, 4)
    if change_ratio is None and price is not None and prev_close not in (None, 0):
        change_ratio = round(price / prev_close - 1, 4)
    amplitude = None
    if high is not None and low is not None and prev_close not in (None, 0):
        amplitude = round((high - low) / prev_close, 4)
    volume_shares = _quote_number(items, "13")
    volume_lots = round(volume_shares / 100) if volume_shares is not None else None
    total_cap = _positive(_quote_number(items, "3541450"))
    float_cap = _positive(_quote_number(items, "3475914"))
    pe = _positive(_quote_number(items, "3153")) or _positive(_quote_number(items, "134152"))
    if pe is None:
        pe = _positive(_quote_number(items, "2942"))
    pb = _positive(_quote_number(items, "1149395")) or _positive(_quote_number(items, "592920"))
    name_value = items.get("name")
    name = str(name_value) if name_value else None
    return QuotePayload(
        symbol_code=str(items.get("5") or secid.code),
        name=name,
        price=price,
        change=change,
        change_ratio=change_ratio,
        open=open_,
        high=high,
        low=low,
        prev_close=prev_close,
        limit_up=_positive(_quote_number(items, "69")),
        limit_down=_positive(_quote_number(items, "70")),
        avg_price=_positive(_quote_number(items, "24")),
        volume_lots=volume_lots,
        amount=_quote_number(items, "19"),
        turnover_rate=parse_percent_ratio(_quote_number(items, "1968584")),
        amplitude=amplitude,
        volume_ratio=_positive(_quote_number(items, "1771976")),
        pe=pe,
        pe_ttm=pe,
        pb=pb,
        total_market_cap=total_cap,
        float_market_cap=float_cap,
        as_of=_parse_ths_as_of(items.get("updateTime")),
        source=SOURCE_KEY,
    )


__all__ = ["fetch_quote"]
