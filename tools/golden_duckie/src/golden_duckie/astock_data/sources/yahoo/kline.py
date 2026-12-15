"""Yahoo Finance K-line adapter."""

from __future__ import annotations

import math
from datetime import datetime as DateTime
from typing import Any

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import KlineBar
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError
from golden_duckie.core.format import format_epoch_bar_timestamp
from golden_duckie.core.parse import normalize_timestamp, parse_float
from golden_duckie.core.types import Adjust, Period, SecID

from .common import (
    _PERIODS,
    _RESAMPLE_DAYS,
    _RESAMPLED,
    _Bar,
    _fetch_chart,
    format_secid_symbol,
)


def _series(result: dict[str, Any], key: str) -> list[Any]:
    indicators = result.get("indicators")
    if not isinstance(indicators, dict):
        return []
    quote = indicators.get("quote")
    if not isinstance(quote, list) or not quote:
        return []
    first = quote[0]
    if not isinstance(first, dict):
        return []
    values = first.get(key)
    return values if isinstance(values, list) else []


def _adjclose(result: dict[str, Any]) -> list[Any]:
    indicators = result.get("indicators")
    if not isinstance(indicators, dict):
        return []
    block = indicators.get("adjclose")
    if not isinstance(block, list) or not block:
        return []
    first = block[0]
    if not isinstance(first, dict):
        return []
    values = first.get("adjclose")
    return values if isinstance(values, list) else []


def _extract_bars(
    result: dict[str, Any],
    period: Period,
    adjust: Adjust,
) -> list[_Bar]:
    timestamps = result.get("timestamp")
    if not isinstance(timestamps, list):
        return []
    opens = _series(result, "open")
    highs = _series(result, "high")
    lows = _series(result, "low")
    closes = _series(result, "close")
    volumes = _series(result, "volume")
    adj = _adjclose(result)

    raw: list[_Bar] = []
    first_raw: float | None = None
    first_adjusted: float | None = None
    for index, stamp in enumerate(timestamps):
        timestamp = parse_float(stamp)
        close = parse_float(closes[index]) if index < len(closes) else None
        if timestamp is None or timestamp <= 0 or close is None:
            continue
        open_ = parse_float(opens[index]) if index < len(opens) else None
        high = parse_float(highs[index]) if index < len(highs) else None
        low = parse_float(lows[index]) if index < len(lows) else None
        if open_ is None or high is None or low is None:
            continue
        adjusted_close = parse_float(adj[index]) if index < len(adj) else None
        if first_raw is None and adjusted_close is not None and adjusted_close != 0 and close != 0:
            first_raw, first_adjusted = close, adjusted_close
        ratio: float | None = None
        if (
            adjust is not Adjust.NONE
            and adjusted_close is not None
            and adjusted_close != 0
            and close != 0
        ):
            ratio = adjusted_close / close
        if ratio is not None and adjusted_close is not None:
            open_ *= ratio
            high *= ratio
            low *= ratio
            close = adjusted_close
        volume = parse_float(volumes[index]) if index < len(volumes) else None
        raw.append(
            _Bar(
                when=format_epoch_bar_timestamp(timestamp, period),
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=int(volume) if volume is not None else None,
            )
        )

    if (
        adjust is Adjust.BACKWARD
        and len(raw) > 0
        and first_raw is not None
        and first_raw != 0
        and first_adjusted is not None
        and first_adjusted != 0
    ):
        # adjclose normalizes the *latest* bar to its raw close (前复权). Scale
        # the series so the oldest bar keeps its raw close instead (后复权).
        first_ratio = first_raw / first_adjusted
        if not math.isclose(first_ratio, 1.0):
            raw = [
                _Bar(
                    when=bar.when,
                    open=bar.open * first_ratio,
                    high=bar.high * first_ratio,
                    low=bar.low * first_ratio,
                    close=bar.close * first_ratio,
                    volume=bar.volume,
                )
                for bar in raw
            ]
    return raw


def _merge_bars(bars: list[_Bar], minutes: int) -> list[_Bar]:
    """Bucket 15m bars into ``minutes`` bars (Yahoo answers 30m with 60m).

    Bucketing by clock time (not by consecutive pairs) keeps the 11:30 closing
    auction bar separate from 13:00 after the A-share lunch break, which is how
    Yahoo labels its own 30m series.
    """
    if minutes <= 0:
        return bars
    grouped: dict[tuple[str, int, int], list[_Bar]] = {}
    for bar in bars:
        moment = DateTime.fromisoformat(bar.when)
        key = (moment.date().isoformat(), moment.hour, moment.minute // minutes * minutes)
        grouped.setdefault(key, []).append(bar)

    merged: list[_Bar] = []
    for chunk in grouped.values():
        volumes = [bar.volume for bar in chunk if bar.volume is not None]
        merged.append(
            _Bar(
                when=chunk[0].when,
                open=chunk[0].open,
                high=max(bar.high for bar in chunk),
                low=min(bar.low for bar in chunk),
                close=chunk[-1].close,
                volume=sum(volumes) if volumes else None,
            )
        )
    return merged


def _resample(bars: list[_Bar], period: Period) -> list[_Bar]:
    """Collapse daily bars into weeks/months labelled by the last trading day.

    Yahoo labels a weekly bar with the week's first day (usually Monday) and a
    monthly bar with the month's first day. Resampling labels each bar with
    the last trading day of its period so dataset merges stay consistent.
    """
    grouped: dict[tuple[int, int] | tuple[int, int, int], list[_Bar]] = {}
    for bar in bars:
        day = DateTime.fromisoformat(bar.when).date()
        if period is Period.WEEKLY:
            year, week, _ = day.isocalendar()
            key: tuple[int, int] | tuple[int, int, int] = (year, week)
        else:
            key = (day.year, day.month)
        grouped.setdefault(key, []).append(bar)

    resampled: list[_Bar] = []
    for chunk in grouped.values():
        volumes = [bar.volume for bar in chunk if bar.volume is not None]
        resampled.append(
            _Bar(
                when=chunk[-1].when,
                open=chunk[0].open,
                high=max(bar.high for bar in chunk),
                low=min(bar.low for bar in chunk),
                close=chunk[-1].close,
                volume=sum(volumes) if volumes else None,
            )
        )
    return resampled


async def fetch_kline(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:
    """K-line payload for the shared ``_fetch_bars`` contract."""

    symbol = format_secid_symbol(secid)
    if symbol is None:
        raise InvalidInputError(f"Yahoo has no symbol mapping for {label!r}.")
    period = Period(period)
    adjust = Adjust(adjust)
    if period in _RESAMPLED:
        # Weekly/monthly labels must be the last trading day, and Yahoo's own
        # weekly/monthly bars are labelled with the period's first day.
        meta, result = await _fetch_chart(
            symbol,
            Period.DAILY,
            limit,
            lookback_days=max(limit, 1) * _RESAMPLE_DAYS[period],
        )
        bars = _resample(_extract_bars(result, Period.DAILY, adjust), period)
    else:
        meta, result = await _fetch_chart(symbol, period, limit)
        bars = _merge_bars(_extract_bars(result, period, adjust), _PERIODS[period][2])
    if limit > 0:
        bars = bars[-limit:]
    if not bars:
        raise SourcePayloadError(f"no usable Yahoo K-line rows for {label!r}.")

    # A-share volume is reported in shares upstream; workspace K-line volume
    # is expressed in lots (1 lot = 100 shares).
    is_a_share = symbol.endswith((".SS", ".SZ", ".BJ"))
    rows: list[KlineBar] = []
    prev: float | None = None
    for bar in bars:
        volume = bar.volume
        if volume is not None and is_a_share:
            volume //= 100
        change = round(bar.close - prev, 4) if prev is not None else None
        change_ratio = round(bar.close / prev - 1, 6) if prev is not None and prev != 0 else None
        amplitude = (
            round((bar.high - bar.low) / prev, 6) if prev is not None and prev != 0 else None
        )
        amount = (
            round(volume * 100 * ((bar.open + bar.close + bar.high + bar.low) / 4), 2)
            if is_a_share and volume is not None and volume != 0
            else None
        )
        rows.append(
            KlineBar(
                timestamp=normalize_timestamp(bar.when, period),
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=int(volume) if volume is not None else None,
                amount=amount,
                amplitude=amplitude,
                change_ratio=change_ratio,
                change=change,
                turnover_rate=None,
            )
        )
        prev = bar.close

    return {
        "symbol_code": secid.code,
        "name": meta.get("shortName") or meta.get("longName"),
        "bars": rows,
        "source": "yahoo",
        "estimated_amount": is_a_share,
    }


__all__ = ["fetch_kline"]
