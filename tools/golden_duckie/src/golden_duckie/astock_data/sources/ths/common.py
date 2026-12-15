"""Tonghuashun shared constants and instrument helpers."""

from __future__ import annotations

import json
from datetime import datetime as DateTime
from typing import Any

from golden_duckie.core.errors import (
    SourcePayloadError,
)
from golden_duckie.core.parse import (
    parse_float,
)
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

SOURCE_KEY: str = "ths"
SOURCE_NAME: str = "同花顺"
THS_KLINE_URL: str = "https://quota-h.10jqka.com.cn/fuyao/common_hq_aggr/quote/v1/single_kline"
THS_DATA_FIELDS: tuple[str, ...] = ("1", "7", "8", "9", "11", "13", "19")
_THS_PERIOD_MAP: dict[Period, str] = {
    Period.DAILY: "day_1",
    Period.WEEKLY: "week_1",
    Period.MONTHLY: "month_1",
    Period.MIN5: "min_5",
    Period.MIN15: "min_15",
    Period.MIN30: "min_30",
    Period.MIN60: "min_60",
}
_THS_ADJUST_MAP: dict[Adjust, str] = {
    Adjust.NONE: "actual",
    Adjust.FORWARD: "forward",
    Adjust.BACKWARD: "backward",
}
_THS_QUOTE_URL: str = "https://d.10jqka.com.cn/v2/realhead/{key}/last.js"
THS_QUOTE_REFERER: str = "https://stockpage.10jqka.com.cn/"
THS_KLINE_REFERER: str = "https://stock.10jqka.com.cn/"
_THS_F10_BASE_URL: str = "https://basic.10jqka.com.cn"
THS_F10_REFERER: str = "https://basic.10jqka.com.cn/"


def _is_index(secid: SecID) -> bool:
    return (secid.market is MarketType.SH and secid.code.startswith("000")) or (
        secid.market is MarketType.SZ and secid.code.startswith("399")
    )


def _ths_symbol(secid: SecID) -> tuple[str, str]:
    """Map a two-market secid to (Tonghuashun code, market id)."""
    code = secid.code
    market = secid.market
    if market is MarketType.SH:
        if code.startswith("000"):
            prefix = "1A" if code in ("000001", "000002", "000003") else "1B"
            return f"{prefix}{code[2:]}", "16"
        if code.startswith("5"):
            return code, "20"
        return code, "18" if code.startswith("900") else "17"
    if code.startswith("399"):
        return code, "32"
    if code.startswith(("15", "16", "18")):
        return code, "36"
    if code.startswith("12"):
        return code, "35"
    if code.startswith("11"):
        return code, "19"
    return code, "34" if code.startswith("200") else "33"


def _is_a_share_stock(secid: SecID) -> bool:
    """Whether Tonghuashun F10 pages are available for this A-share stock code."""
    if secid.market not in (MarketType.SH, MarketType.SZ) or _is_index(secid):
        return False
    code = secid.code
    if secid.market is MarketType.SH:
        return code.startswith(("6",))
    return code.startswith(("0", "3"))


def _ths_quote_path(secid: SecID) -> str | None:
    if secid.market not in (MarketType.SH, MarketType.SZ):
        return None
    if _is_index(secid):
        ths_code, _ = _ths_symbol(secid)
        return f"zs_{ths_code}"
    return f"hs_{secid.code}"


def _parse_jsonp(text: str) -> dict[str, Any]:
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        raise SourcePayloadError(f"Tonghuashun JSONP response is malformed: {text[:120]!r}")
    try:
        payload = json.loads(text[start + 1 : end])
    except json.JSONDecodeError as exc:
        raise SourcePayloadError(
            f"Tonghuashun JSONP response is not valid JSON: {text[:120]!r}"
        ) from exc
    if not isinstance(payload, dict):
        raise SourcePayloadError("Tonghuashun JSONP response is not an object.")
    return payload


def _quote_number(items: dict[str, object], key: str) -> float | None:
    return parse_float(items.get(key))


def _positive(value: float | None) -> float | None:
    return value if value is not None and value > 0 else None


def _parse_ths_as_of(value: object) -> DateTime | None:
    text = str(value or "").strip()
    if len(text) < 16:
        return None
    try:
        return DateTime.fromisoformat(text[:16])
    except ValueError:
        return None


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "THS_DATA_FIELDS",
    "THS_F10_REFERER",
    "THS_KLINE_URL",
    "THS_QUOTE_REFERER",
    "_is_a_share_stock",
    "_is_index",
    "_parse_jsonp",
    "_parse_ths_as_of",
    "_positive",
    "_quote_number",
    "_ths_quote_path",
    "_ths_symbol",
]
