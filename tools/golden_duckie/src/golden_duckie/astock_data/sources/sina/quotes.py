"""Provider module."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from datetime import datetime as DateTime

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.astock_data.models import (
    FXRate,
    QuoteLevel,
)
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import CN_TZ, parse_float, parse_source_date
from golden_duckie.core.types import MarketType, SecID

from .common import (
    _SINA_FUTURES_QUOTE_SYMBOLS,
    _SINA_HKD_CNY_URL,
    _SINA_QUOTE_HOST,
    _SINA_QUOTE_PATH,
    _SINA_REFERER,
    SOURCE_KEY,
)


def format_secid_symbol(secid: SecID) -> str | None:
    market = secid.market
    if market is MarketType.SH:
        return f"sh{secid.code}"
    if market is MarketType.SZ:
        return f"sz{secid.code}"
    return None


def _sina_is_index(secid: SecID) -> bool:
    market = secid.market
    code = secid.code
    return (market is MarketType.SH and code.startswith("000")) or (
        market is MarketType.SZ and code.startswith("399")
    )


def _sina_levels(fields: list[str], start: int) -> list[QuoteLevel]:
    levels: list[QuoteLevel] = []
    for offset in range(5):
        volume = parse_float(fields[start + offset * 2])
        price = parse_float(fields[start + offset * 2 + 1])
        if price is not None and price > 0:
            levels.append(
                QuoteLevel(
                    price=round(price, 4),
                    volume=int(volume) if volume is not None else None,
                )
            )
    return levels


def build_quote(secid: SecID, fields: list[str]) -> QuotePayload:
    if len(fields) < 32:
        raise SourcePayloadError("Sina quote response has fewer than 32 fields.")

    open_ = parse_float(fields[1])
    prev_close = parse_float(fields[2])
    price = parse_float(fields[3])
    high = parse_float(fields[4])
    low = parse_float(fields[5])
    volume = parse_float(fields[8])
    amount = parse_float(fields[9])
    date = fields[30].strip()
    clock = fields[31].strip()

    change: float | None = None
    change_ratio: float | None = None
    if price is not None and prev_close not in (None, 0):
        change = round(price - prev_close, 4)
        change_ratio = round(change / prev_close, 4)
    amplitude = (
        round((high - low) / prev_close, 4)
        if high is not None and low is not None and prev_close not in (None, 0)
        else None
    )
    is_index = _sina_is_index(secid)
    volume_lots = None
    if volume is not None:
        volume_lots = int(volume if is_index else volume / 100)

    try:
        as_of = DateTime.fromisoformat(f"{date}T{clock}")
    except ValueError:
        as_of = None

    return QuotePayload(
        symbol_code=secid.code,
        name=fields[0].strip() or None,
        price=round(price, 4) if price is not None else None,
        change=change,
        change_ratio=change_ratio,
        open=round(open_, 4) if open_ is not None else None,
        high=round(high, 4) if high is not None else None,
        low=round(low, 4) if low is not None else None,
        prev_close=round(prev_close, 4) if prev_close is not None else None,
        limit_up=None,
        limit_down=None,
        avg_price=None,
        volume_lots=volume_lots,
        amount=amount,
        turnover_rate=None,
        amplitude=amplitude,
        volume_ratio=None,
        pe=None,
        pe_ttm=None,
        pb=None,
        total_market_cap=None,
        float_market_cap=None,
        as_of=as_of,
        source=SOURCE_KEY,
        bid_levels=_sina_levels(fields, 10),
        ask_levels=_sina_levels(fields, 20),
    )


async def fetch_quote(secid: SecID) -> QuotePayload | None:
    symbol = format_secid_symbol(secid)
    if symbol is None:
        return None
    text = await get_text(
        f"{_SINA_QUOTE_HOST}/{_SINA_QUOTE_PATH}{int(time.time() * 1000)}&list={symbol}",
        referer=_SINA_REFERER,
        encoding="gbk",
    )
    start = text.find('"')
    end = text.rfind('"')
    if start < 0 or end <= start + 1:
        return None
    fields = text[start + 1 : end].split(",")
    if not fields or not fields[0].strip():
        return None
    try:
        return build_quote(secid, fields)
    except ValueError as exc:
        raise SourcePayloadError(f"Sina returned invalid quote data for {secid}.") from exc


def _sina_futures_as_of(date_text: str, time_text: str) -> DateTime | None:
    """Combine Sina's ``YYYY-MM-DD`` + ``HHMMSS`` / ``HH:MM:SS`` into Beijing datetime."""
    day = date_text.strip()
    if not day:
        return None
    clock = time_text.strip().replace(":", "")[:6]
    if clock.isdigit() and len(clock) == 6:
        try:
            return (
                DateTime.strptime(f"{day}T{clock}", "%Y-%m-%dT%H%M%S")
                .replace(tzinfo=CN_TZ)
                .replace(tzinfo=None)
            )
        except ValueError:
            pass
    try:
        return DateTime.fromisoformat(day)
    except ValueError:
        return None


def build_futures_quote(secid: SecID, symbol: str, fields: Sequence[str]) -> QuotePayload:
    """Realtime quote for a Sina domestic (``nf_``) or global (``hf_``) contract.

    Domestic futures carry OHLC, last, previous settlement, open interest and
    volume; global futures/spots carry last, bid/ask, high, low, previous close
    and open but no volume. Both are field-position parsers, so the guards here
    are the contract.
    """
    domestic = symbol.startswith("nf_")
    if domestic:
        if len(fields) < 18:
            raise SourcePayloadError(
                f"Sina returned {len(fields)} fields for {symbol}, expected 18."
            )
        name = fields[0].strip() or None
        open_ = parse_float(fields[2])
        high = parse_float(fields[3])
        low = parse_float(fields[4])
        bid = parse_float(fields[6])
        ask = parse_float(fields[7])
        price = parse_float(fields[8])
        prev_close = parse_float(fields[10])
        bid_volume = parse_float(fields[11])
        ask_volume = parse_float(fields[12])
        volume = parse_float(fields[14])
        as_of = _sina_futures_as_of(fields[17], fields[1])
    else:
        if len(fields) < 14:
            raise SourcePayloadError(
                f"Sina returned {len(fields)} fields for {symbol}, expected 14."
            )
        price = parse_float(fields[0])
        bid = parse_float(fields[2])
        ask = parse_float(fields[3])
        high = parse_float(fields[4])
        low = parse_float(fields[5])
        prev_close = parse_float(fields[7])
        open_ = parse_float(fields[8])
        bid_volume = None
        ask_volume = None
        volume = None
        name = fields[13].strip() or None
        as_of = _sina_futures_as_of(fields[12], fields[6])

    change: float | None = None
    change_ratio: float | None = None
    if price is not None and prev_close not in (None, 0):
        change = round(price - prev_close, 4)
        change_ratio = round(change / prev_close, 4)
    amplitude = (
        round((high - low) / prev_close, 4)
        if high is not None and low is not None and prev_close not in (None, 0)
        else None
    )
    levels_bid = (
        [
            QuoteLevel(
                price=round(bid, 4), volume=int(bid_volume) if bid_volume is not None else None
            )
        ]
        if bid is not None and bid != 0
        else None
    )
    levels_ask = (
        [
            QuoteLevel(
                price=round(ask, 4), volume=int(ask_volume) if ask_volume is not None else None
            )
        ]
        if ask is not None and ask != 0
        else None
    )

    return QuotePayload(
        # Store the workspace secid code rather than Sina's local ``AL0``
        # alias so the identifier stays stable.
        symbol_code=secid.code,
        name=name,
        price=round(price, 4) if price is not None else None,
        change=change,
        change_ratio=change_ratio,
        open=round(open_, 4) if open_ is not None else None,
        high=round(high, 4) if high is not None else None,
        low=round(low, 4) if low is not None else None,
        prev_close=round(prev_close, 4) if prev_close is not None else None,
        limit_up=None,
        limit_down=None,
        avg_price=None,
        volume_lots=int(volume) if volume is not None else None,
        amount=None,
        turnover_rate=None,
        amplitude=amplitude,
        volume_ratio=None,
        pe=None,
        pe_ttm=None,
        pb=None,
        total_market_cap=None,
        float_market_cap=None,
        as_of=as_of,
        source=SOURCE_KEY,
        bid_levels=levels_bid,
        ask_levels=levels_ask,
    )


async def fetch_futures_quote(secid: SecID) -> QuotePayload | None:
    """Realtime quote for spot gold, crude oil and the futures main contracts.

    Uses the ``hq.sinajs.cn`` JSONP quote endpoint for the mapped instruments.
    """
    symbol = _SINA_FUTURES_QUOTE_SYMBOLS.get(secid)
    if symbol is None:
        return None
    text = await get_text(
        f"{_SINA_QUOTE_HOST}/{_SINA_QUOTE_PATH}{int(time.time() * 1000)}&list={symbol}",
        referer=_SINA_REFERER,
        encoding="gbk",
    )
    start = text.find('"')
    end = text.rfind('"')
    if start < 0 or end <= start + 1:
        return None
    fields = text[start + 1 : end].split(",")
    if not fields or not fields[0].strip():
        return None
    return build_futures_quote(secid, symbol, fields)


async def fetch_hkd_cny_rate() -> FXRate:
    """Latest HKD/CNY rate from Sina FX."""
    fx_secid = SecID(MarketType.FX_FIXING, "HKDCNYC")
    text = await get_text(
        _SINA_HKD_CNY_URL,
        referer=_SINA_REFERER,
        encoding="gbk",
    )
    start = text.find('"')
    end = text.rfind('"')
    if start < 0 or end <= start + 1:
        raise SourcePayloadError("no HKD/CNY rate data returned.")
    fields = text[start + 1 : end].split(",")
    if len(fields) < 2:
        raise SourcePayloadError("unexpected HKD/CNY Sina payload.")
    rate = parse_float(fields[1])
    if rate is None:
        raise SourcePayloadError("no HKD/CNY rate value returned.")
    date_text = next(
        (f for f in reversed(fields) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", f)),
        None,
    )
    return FXRate(
        ok=True,
        source=SOURCE_KEY,
        secid=fx_secid,
        date=parse_source_date(date_text),
        rate=rate,
    )
