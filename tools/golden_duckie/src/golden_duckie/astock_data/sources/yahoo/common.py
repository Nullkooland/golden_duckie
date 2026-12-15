"""Yahoo Finance source constants, symbol mapping and transport."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from golden_duckie.core.errors import (
    HostCoolingDownError,
    SourcePayloadError,
    UpstreamError,
)
from golden_duckie.core.http import get_json
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.types import DATE_PERIODS, MarketType, Period, SecID

log = logging.getLogger(__name__)

_YAHOO_HOME_URL: str = "https://finance.yahoo.com"
_YAHOO_REFERER: str = f"{_YAHOO_HOME_URL}/"
_YAHOO_CHART_HOST: str = "https://query1.finance.yahoo.com"
_YAHOO_CHART_PATH: str = "v8/finance/chart"
SOURCE_KEY: str = "yahoo"
SOURCE_NAME: str = "Yahoo Finance"
# Yahoo blocks mainland-China IPs (HTTP 403) and rate-limits shared VPN exits
# (HTTP 429); keep a process-level circuit breaker for repeated failures.
_YAHOO_BLOCK_SECONDS: float = 300.0
_blocked_until: float = 0.0
_YAHOO_HEADERS: dict[str, str] = {
    "Accept": "application/json, text/plain, */*",
    "Referer": _YAHOO_REFERER,
    "Origin": _YAHOO_HOME_URL,
}

# secid -> Yahoo symbol, for the instruments whose code is not derivable.
_YAHOO_SYMBOL_MAP: dict[SecID, str] = {
    SecID(MarketType.GLOBAL_INDEX, "HSI"): "^HSI",
    SecID(MarketType.HK_INDEX, "HSTECH"): "HSTECH.HK",
    SecID(MarketType.GLOBAL_INDEX, "DJIA"): "^DJI",
    SecID(MarketType.GLOBAL_INDEX, "SPX"): "^GSPC",
    SecID(MarketType.GLOBAL_INDEX, "NDX"): "^IXIC",
    SecID(MarketType.US_INDEX, "SOX"): "^SOX",
    SecID(MarketType.GLOBAL_INDEX, "UDI"): "DX-Y.NYB",
    SecID(MarketType.US_TREASURY, "US10Y"): "^TNX",
    SecID(MarketType.CSI, "930955"): "930955.SS",  # CSI Dividend Low Volatility 100
    SecID(MarketType.ICE, "B00Y"): "BZ=F",
    SecID(MarketType.NYMEX, "CL00Y"): "CL=F",
    SecID(MarketType.FX_FIXING, "HKDCNYC"): "HKDCNY=X",  # HKD/CNY spot pair
}
# Secids that Yahoo Finance does not cover.
_YAHOO_UNSUPPORTED: frozenset[SecID] = frozenset(
    [
        SecID(MarketType.SHFE, "aum"),  # 沪金主连: SHFE, no Yahoo symbol
        SecID(MarketType.SHFE, "cum"),  # 沪铜主连
        SecID(MarketType.SHFE, "alm"),  # 沪铝主连
        SecID(MarketType.DCE, "lhm"),  # 生猪主连: DCE
        SecID(MarketType.INE, "scm"),  # 上海原油: INE
        SecID(MarketType.SGE, "SHAU"),  # 上海金: SGE official close
        SecID(
            MarketType.GLOBAL_SPOT, "XAU"
        ),  # 现货黄金: Yahoo's XAUUSD=X is delisted; GC=F is a future, not spot
        SecID(MarketType.CNAL_SPOT, "alspot1"),  # 长江有色现货
        SecID(MarketType.CNAL_SPOT, "cuspot3"),
        SecID(MarketType.CNAL_SPOT, "znspot1"),
        SecID(MarketType.CNAL_SPOT, "pbspot1"),
        SecID(MarketType.CNAL_SPOT, "nispot1"),
        SecID(MarketType.CNAL_SPOT, "snspot1"),
        SecID(
            MarketType.FX_FIXING, "USDCNYC"
        ),  # PBOC fixing; Yahoo's CNY=X is the onshore spot, not the mid-rate
    ]
)

# period -> (yahoo interval, max lookback in days, merge into N-minute buckets)
_PERIODS: dict[Period, tuple[str, int, int]] = {
    Period.MIN5: ("5m", 55, 1),
    Period.MIN15: ("15m", 55, 1),
    # Yahoo answers 30m with 60m bars, so fetch 15m and bucket it into 30m.
    Period.MIN30: ("15m", 55, 30),
    Period.MIN60: ("60m", 700, 1),
    Period.DAILY: ("1d", 0, 1),
    Period.WEEKLY: ("1wk", 0, 1),
    Period.MONTHLY: ("1mo", 0, 1),
}
_DAYS_PER_BAR: dict[Period, float] = {
    Period.MIN5: 5 / 1440,
    Period.MIN15: 15 / 1440,
    Period.MIN30: 30 / 1440,
    Period.MIN60: 60 / 1440,
    Period.DAILY: 1.6,
    Period.WEEKLY: 8.0,
    Period.MONTHLY: 32.0,
}
_RESAMPLED: frozenset[Period] = frozenset([Period.WEEKLY, Period.MONTHLY])
# Daily bars needed for one weekly / monthly bar (incl. holidays/weekends).
_RESAMPLE_DAYS: dict[Period, float] = {Period.WEEKLY: 11.2, Period.MONTHLY: 52.0}


@dataclass(frozen=True, slots=True)
class _Bar:
    """One parsed bar with its timestamp already in Beijing time."""

    when: str
    open: float
    high: float
    low: float
    close: float
    volume: int | None


def _reset_state() -> None:
    """Clear the process-level circuit breaker (tests / manual recovery)."""
    global _blocked_until
    _blocked_until = 0.0


def _check_blocked() -> None:
    remaining = _blocked_until - time.monotonic()
    if remaining > 0:
        raise HostCoolingDownError(
            f"Yahoo Finance is skipped for {remaining:.0f}s after a recent upstream/geo block."
        )


def _mark_blocked() -> None:
    global _blocked_until
    _blocked_until = time.monotonic() + _YAHOO_BLOCK_SECONDS


def format_secid_symbol(secid: SecID) -> str | None:
    """Map a workspace secid to a Yahoo symbol, or None when uncovered.

    A-share stocks and indices are derivable (``1.600519`` -> ``600519.SS``,
    ``0.399001`` -> ``399001.SZ``, 北交所 -> ``.BJ``); everything else comes
    from :data:`_YAHOO_SYMBOL_MAP`.
    """
    if secid in _YAHOO_UNSUPPORTED:
        return None
    mapped = _YAHOO_SYMBOL_MAP.get(secid)
    if mapped is not None:
        return mapped
    market = secid.market
    code = secid.code
    suffix = {MarketType.SH: ".SS", MarketType.SZ: ".SZ"}.get(market)
    if suffix is None or not (code.isdigit() and len(code) == 6):
        return None
    if market is MarketType.SZ and code.startswith(("4", "8", "920")):
        return f"{code}.BJ"
    return f"{code}{suffix}"


def _parse_chart_payload(body: dict[str, Any], label: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return ``(meta, result)`` from a chart payload or raise a typed error."""
    chart = body.get("chart")
    if not isinstance(chart, dict):
        raise SourcePayloadError(f"no Yahoo chart payload for {label!r}.")
    error = chart.get("error")
    if isinstance(error, dict) and error:
        description = error.get("description") or error.get("code") or "unknown error"
        raise SourcePayloadError(f"Yahoo rejected {label!r}: {description}.")
    results = chart.get("result")
    if not isinstance(results, list) or not results:
        raise SourcePayloadError(f"no Yahoo chart result for {label!r}.")
    result = results[0]
    if not isinstance(result, dict):
        raise SourcePayloadError(f"malformed Yahoo chart result for {label!r}.")
    meta = result.get("meta")
    return (meta if isinstance(meta, dict) else {}), result


async def _fetch_chart(
    symbol: str, period: Period, limit: int, lookback_days: float | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    _check_blocked()
    interval, max_num_lookback_days, _ = _PERIODS[period]
    end = int(get_now_cn().timestamp())
    if period in DATE_PERIODS:
        days = lookback_days
        if days is None:
            days = max(limit, 1) * _DAYS_PER_BAR[period]
        start = max(0, end - int(days * 86400))
    else:
        requested = max(limit, 1) * _DAYS_PER_BAR[period] * 3
        lookback = min(requested, max_num_lookback_days)
        start = end - int(lookback * 86400)

    try:
        body = await get_json(
            f"{_YAHOO_CHART_HOST}/{_YAHOO_CHART_PATH}/{symbol}",
            {
                "period1": str(start),
                "period2": str(end + 86400),
                "interval": interval,
                "includePrePost": "false",
                "events": "div,splits",
            },
            headers=_YAHOO_HEADERS,
        )
    except UpstreamError:
        _mark_blocked()
        raise
    _reset_state()
    meta, result = _parse_chart_payload(body, symbol)
    return meta, result


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "_Bar",
    "_check_blocked",
    "_fetch_chart",
    "_parse_chart_payload",
    "_reset_state",
    "format_secid_symbol",
]
