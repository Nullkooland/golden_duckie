"""Tencent real-time quote adapters."""

from collections.abc import Sequence

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import parse_float, parse_int, parse_percent_ratio
from golden_duckie.core.types import MarketType, SecID

from .common import (
    _TENCENT_QUOTE_HOST,
    _TENCENT_REFERER,
    SOURCE_KEY,
    _parse_tencent_as_of,
    format_secid_symbol,
)


async def _get_quote_fields(symbols: Sequence[str]) -> dict[str, list[str]]:
    if not symbols:
        return {}
    text = await get_text(
        f"{_TENCENT_QUOTE_HOST}/q={','.join(symbols)}",
        referer=_TENCENT_REFERER,
        encoding="gbk",
    )
    quotes: dict[str, list[str]] = {}
    for line in text.split(";"):
        line = line.strip()
        if not line.startswith("v_"):
            continue
        name, sep, payload = line.partition("=")
        if not sep:
            continue
        fields = payload.strip().strip('"').split("~")
        if len(fields) >= 35:
            quotes[name[2:]] = fields
    return quotes


async def _get_futures_fields(symbols: list[str]) -> dict[str, list[str]]:
    if not symbols:
        return {}
    text = await get_text(
        f"{_TENCENT_QUOTE_HOST}/q={','.join(symbols)}",
        referer=_TENCENT_REFERER,
        encoding="gbk",
    )
    quotes: dict[str, list[str]] = {}
    for line in text.split(";"):
        line = line.strip()
        if not line.startswith("v_"):
            continue
        name, sep, payload = line.partition("=")
        if not sep:
            continue
        fields = payload.strip().strip('"').split(",")
        if len(fields) >= 14:
            quotes[name[2:]] = fields
    return quotes


def build_quote(secid: SecID, fields: list[str]) -> QuotePayload:
    def field_value(index: int) -> float | None:
        return parse_float(fields[index]) if index < len(fields) else None

    def percent_ratio_value(index: int) -> float | None:
        return parse_percent_ratio(fields[index]) if index < len(fields) else None

    market = secid.market
    code = secid.code
    is_a_share = market in (MarketType.SZ, MarketType.SH)
    is_index = (market is MarketType.SH and code.startswith("000")) or (
        market is MarketType.SZ and code.startswith("399")
    )
    is_stock = is_a_share and not is_index
    price = field_value(3)
    amount = field_value(37)
    if amount is not None and is_a_share:
        amount *= 1e4
    else:
        amount = None
    total_cap = field_value(45)
    float_cap = field_value(44)
    if total_cap is not None and is_stock:
        total_cap *= 1e8
    else:
        total_cap = None
    if float_cap is not None and is_stock:
        float_cap *= 1e8
    else:
        float_cap = None
    high = field_value(33)
    low = field_value(34)
    prev_close = field_value(4)
    amplitude = percent_ratio_value(43) if is_a_share else None
    if (
        amplitude is None
        and high is not None
        and low is not None
        and prev_close is not None
        and prev_close != 0
    ):
        amplitude = round((high - low) / prev_close, 4)

    return QuotePayload(
        symbol_code=fields[2] if len(fields) > 2 else code,
        name=fields[1] if len(fields) > 1 else None,
        price=price,
        change=field_value(31),
        change_ratio=percent_ratio_value(32),
        open=field_value(5),
        high=high,
        low=low,
        prev_close=prev_close,
        limit_up=field_value(47) if is_stock else None,
        limit_down=field_value(48) if is_stock else None,
        avg_price=field_value(51) if is_stock else None,
        volume_lots=parse_int(field_value(6)),
        amount=amount,
        turnover_rate=percent_ratio_value(38) if is_stock else None,
        amplitude=amplitude,
        volume_ratio=field_value(49) if is_stock else None,
        pe=field_value(39) if is_stock else None,
        pe_ttm=field_value(39) if is_stock else None,
        pb=field_value(46) if is_stock else None,
        total_market_cap=total_cap,
        float_market_cap=float_cap,
        as_of=_parse_tencent_as_of(fields[30] if len(fields) > 30 else None),
        source=SOURCE_KEY,
    )


async def fetch_quote(secid: SecID) -> QuotePayload | None:
    symbol = format_secid_symbol(secid)
    if symbol is None or symbol.startswith("hf_"):
        return None
    quotes = await _get_quote_fields([symbol])
    fields = quotes.get(symbol)
    return build_quote(secid, fields) if fields is not None else None


async def fetch_quotes(secids: Sequence[SecID]) -> dict[SecID, QuotePayload]:
    """Batch quote snapshot for non-futures symbols, keyed by secid."""
    symbols = {
        secid: symbol
        for secid in dict.fromkeys(secids)
        if (symbol := format_secid_symbol(secid)) is not None and not symbol.startswith("hf_")
    }
    if not symbols:
        return {}
    fields_map = await _get_quote_fields(list(dict.fromkeys(symbols.values())))
    quotes: dict[SecID, QuotePayload] = {}
    for secid, symbol in symbols.items():
        fields = fields_map.get(symbol)
        if fields is not None:
            quotes[secid] = build_quote(secid, fields)
    return quotes


async def fetch_futures_quotes(secids: Sequence[SecID]) -> dict[SecID, QuotePayload]:
    """Batch quote snapshot for Tencent ``hf_`` futures, keyed by secid."""
    symbols = {
        secid: symbol
        for secid in dict.fromkeys(secids)
        if (symbol := format_secid_symbol(secid)) is not None and symbol.startswith("hf_")
    }
    if not symbols:
        return {}
    fields_map = await _get_futures_fields(list(dict.fromkeys(symbols.values())))
    quotes: dict[SecID, QuotePayload] = {}
    for secid, symbol in symbols.items():
        fields = fields_map.get(symbol)
        if fields is None or len(fields) == 0:
            continue
        price = parse_float(fields[0])
        prev_close = parse_float(fields[7])
        change = (
            round(price - prev_close, 2) if price is not None and prev_close is not None else None
        )
        quotes[secid] = QuotePayload(
            symbol_code=secid.code,
            name=fields[13] if len(fields) > 13 else None,
            price=price,
            change=change,
            change_ratio=parse_percent_ratio(fields[1]),
            open=parse_float(fields[8]),
            high=parse_float(fields[4]),
            low=parse_float(fields[5]),
            prev_close=prev_close,
            limit_up=None,
            limit_down=None,
            avg_price=None,
            volume_lots=None,
            amount=None,
            turnover_rate=None,
            amplitude=None,
            volume_ratio=None,
            pe=None,
            pe_ttm=None,
            pb=None,
            total_market_cap=None,
            float_market_cap=None,
            as_of=None,
            source=SOURCE_KEY,
        )
    return quotes


__all__ = [
    "build_quote",
    "fetch_futures_quotes",
    "fetch_quote",
    "fetch_quotes",
]
