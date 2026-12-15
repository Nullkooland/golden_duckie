"""Provider module."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.astock_data.models import (
    FXRate,
)
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.parse import (
    get_as_of,
    parse_float,
    parse_int,
    parse_percent_ratio,
    parse_rounded_float,
    parse_source_date,
)
from golden_duckie.core.types import MarketType, SecID

from . import transport
from .common import (
    _KLINE_FIELDS1,
    _KLINE_FIELDS2,
    _KLINE_HOST,
    _KLINE_PATH,
    _QUOTE_FIELDS,
    _QUOTE_HOST,
    _QUOTE_STOCK_PATH,
    _QUOTE_ULIST_PATH,
    _ULIST_PANEL_FIELDS,
    SOURCE_KEY,
)


async def fetch_quote(secid: SecID) -> QuotePayload:
    body = await transport._get_json(
        f"{_QUOTE_HOST}/{_QUOTE_STOCK_PATH}",
        {"secid": str(secid), "fltt": "2", "invt": "2", "fields": _QUOTE_FIELDS},
    )
    data = body.get("data")
    if not isinstance(data, dict) or not data:
        raise SourcePayloadError(
            f"no quote data for secid {secid}; the code may be delisted, or it "
            "is not an A-share, index, futures or spot instrument."
        )
    amount = parse_float(data.get("f48"))
    total_cap = parse_float(data.get("f116"))
    float_cap = parse_float(data.get("f117"))
    return QuotePayload(
        symbol_code=data.get("f57"),
        name=data.get("f58"),
        price=parse_rounded_float(data.get("f43")),
        change=parse_rounded_float(data.get("f169")),
        change_ratio=parse_percent_ratio(data.get("f170")),
        open=parse_rounded_float(data.get("f46")),
        high=parse_rounded_float(data.get("f44")),
        low=parse_rounded_float(data.get("f45")),
        prev_close=parse_rounded_float(data.get("f60")),
        limit_up=parse_rounded_float(data.get("f51")),
        limit_down=parse_rounded_float(data.get("f52")),
        avg_price=parse_rounded_float(data.get("f71")),
        volume_lots=parse_int(data.get("f47")),
        amount=amount,
        turnover_rate=parse_percent_ratio(data.get("f168")),
        amplitude=parse_percent_ratio(data.get("f171")),
        volume_ratio=parse_rounded_float(data.get("f50")),
        pe=parse_rounded_float(data.get("f162")),
        pe_ttm=parse_rounded_float(data.get("f164")),
        pb=parse_rounded_float(data.get("f167")),
        total_market_cap=total_cap,
        float_market_cap=float_cap,
        as_of=get_as_of(data.get("f86")),
        source=SOURCE_KEY,
    )


def _build_ulist_snapshot(secid: SecID, row: dict[str, Any]) -> QuotePayload:
    """Map one ``ulist.np/get`` row onto the shared quote snapshot."""
    return QuotePayload(
        symbol_code=str(row.get("f12") or secid.code),
        name=row.get("f14"),
        price=parse_rounded_float(row.get("f2"), 4),
        change=parse_rounded_float(row.get("f4"), 4),
        change_ratio=parse_percent_ratio(row.get("f3")),
        open=parse_rounded_float(row.get("f17"), 4),
        high=parse_rounded_float(row.get("f15"), 4),
        low=parse_rounded_float(row.get("f16"), 4),
        prev_close=parse_rounded_float(row.get("f18"), 4),
        limit_up=None,
        limit_down=None,
        avg_price=None,
        volume_lots=parse_int(row.get("f5")),
        amount=parse_int(row.get("f6")),
        turnover_rate=None,
        amplitude=None,
        volume_ratio=None,
        pe=None,
        pe_ttm=None,
        pb=None,
        total_market_cap=None,
        float_market_cap=None,
        as_of=get_as_of(row.get("f124")),
        source=SOURCE_KEY,
    )


async def fetch_quotes(
    secids: Sequence[SecID],
    fields: str = _ULIST_PANEL_FIELDS,
) -> dict[SecID, QuotePayload]:
    """Batch quote snapshot via ``ulist.np/get``, keyed by secid."""
    if not secids:
        return {}
    body = await transport._get_json(
        f"{_QUOTE_HOST}/{_QUOTE_ULIST_PATH}",
        {
            "fltt": "2",
            "invt": "2",
            "fields": fields,
            "secids": ",".join(str(item) for item in secids),
        },
    )
    data = body.get("data")
    rows = data.get("diff") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise SourcePayloadError("no quotes returned by EastMoney.")
    quotes: dict[SecID, QuotePayload] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("f12") is None:
            continue
        try:
            market = MarketType(int(row.get("f13")))
        except TypeError, ValueError:
            continue
        secid = SecID(market, str(row.get("f12")))
        quotes[secid] = _build_ulist_snapshot(secid, row)
    if not quotes:
        raise SourcePayloadError("no usable EastMoney quote rows.")
    return quotes


async def fetch_hkd_cny_rate() -> FXRate:
    """Latest HKD/CNY rate from EastMoney K-line."""
    fx_secid = SecID(MarketType.FX_FIXING, "HKDCNYC")
    body = await transport._get_json(
        f"{_KLINE_HOST}/{_KLINE_PATH}",
        {
            "secid": str(fx_secid),
            "klt": "101",
            "fqt": "1",
            "end": "20500101",
            "lmt": "5",
            "fields1": _KLINE_FIELDS1,
            "fields2": _KLINE_FIELDS2,
        },
    )
    data = body.get("data")
    raw_klines = data.get("klines") if isinstance(data, dict) else None
    if not isinstance(raw_klines, list) or not raw_klines:
        raise SourcePayloadError("no HKD/CNY rate data returned.")
    parts = str(raw_klines[-1]).split(",")
    if len(parts) < 3:
        raise SourcePayloadError("unexpected HKD/CNY K-line payload.")
    rate = parse_float(parts[2])
    if rate is None:
        raise SourcePayloadError("no HKD/CNY rate value returned.")
    return FXRate(
        ok=True,
        source=SOURCE_KEY,
        secid=fx_secid,
        date=parse_source_date(parts[0]),
        rate=rate,
    )
