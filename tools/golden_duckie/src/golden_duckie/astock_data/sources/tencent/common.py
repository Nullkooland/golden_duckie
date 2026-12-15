"""Tencent source constants and symbol mapping."""

from __future__ import annotations

from datetime import datetime as DateTime

from golden_duckie.core.parse import CN_TZ
from golden_duckie.core.types import MarketType, Period, SecID

_TENCENT_QUOTE_HOST: str = "https://qt.gtimg.cn"
_TENCENT_KLINE_HOST: str = "https://web.ifzq.gtimg.cn"
_TENCENT_KLINE_PATH: str = "appstock/app/fqkline/get"
_TENCENT_RAW_KLINE_PATH: str = "appstock/app/kline/kline"
_TENCENT_REFERER: str = "https://gu.qq.com/"
_TENCENT_SYMBOL_MAP: dict[SecID, str] = {
    SecID(MarketType.GLOBAL_INDEX, "HSI"): "hkHSI",
    SecID(MarketType.HK_INDEX, "HSTECH"): "hkHSTECH",
    SecID(MarketType.GLOBAL_INDEX, "DJIA"): "usDJI",
    SecID(MarketType.GLOBAL_INDEX, "SPX"): "usINX",
    SecID(MarketType.GLOBAL_INDEX, "NDX"): "usIXIC",
    SecID(MarketType.ICE, "B00Y"): "hf_OIL",
    SecID(MarketType.NYMEX, "CL00Y"): "hf_CL",
}
_TENCENT_PERIODS: dict[Period, str] = {
    Period.DAILY: "day",
    Period.WEEKLY: "week",
    Period.MONTHLY: "month",
}
# fqkline caps every response at 640 rows, so longer requests are paged by date.
_TENCENT_PAGE_SIZE: int = 640
_TENCENT_MAX_PAGES: int = 8
# Calendar days per bar, used to turn a bar budget into a lookback window.
_TENCENT_DAYS_PER_BAR: dict[Period, float] = {
    Period.DAILY: 1.6,
    Period.WEEKLY: 7.5,
    Period.MONTHLY: 31.0,
}
SOURCE_KEY: str = "tencent"
SOURCE_NAME: str = "腾讯行情"


def format_secid_symbol(secid: SecID) -> str | None:
    mapped = _TENCENT_SYMBOL_MAP.get(secid)
    if mapped is not None:
        return mapped
    market = secid.market
    code = secid.code
    if market is MarketType.SH:
        return f"sh{code}"
    if market is MarketType.SZ:
        if code.startswith(("4", "8", "920")):
            return f"bj{code}"
        return f"sz{code}"
    if market is MarketType.HK_STOCK:
        return f"hk{code}"
    return None


def _parse_tencent_as_of(value: object) -> DateTime | None:
    text = str(value or "").strip()
    if not text:
        return None
    for date_format in ("%Y%m%d%H%M%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return DateTime.strptime(text, date_format).replace(tzinfo=CN_TZ).replace(tzinfo=None)
        except ValueError:
            continue
    return None


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "_TENCENT_KLINE_HOST",
    "_TENCENT_KLINE_PATH",
    "_TENCENT_QUOTE_HOST",
    "_TENCENT_RAW_KLINE_PATH",
    "_TENCENT_REFERER",
    "format_secid_symbol",
]
