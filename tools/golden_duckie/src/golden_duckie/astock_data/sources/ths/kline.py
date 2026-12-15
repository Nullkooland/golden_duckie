"""Tonghuashun K-line adapter."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime as DateTime

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import (
    KlineBar,
)
from golden_duckie.core.errors import (
    GoldenDuckieError,
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.http import post_json
from golden_duckie.core.parse import (
    CN_TZ,
    normalize_timestamp,
    parse_float,
    parse_int,
)
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

from .common import (
    _THS_ADJUST_MAP,
    _THS_PERIOD_MAP,
    SOURCE_KEY,
    THS_DATA_FIELDS,
    THS_KLINE_REFERER,
    THS_KLINE_URL,
    _is_index,
    _ths_symbol,
)

_UNSUPPORTED_SZ_PREFIXES: tuple[str, ...] = ("4", "8", "920", "980")


def _is_supported_symbol(secid: SecID) -> bool:
    """Whether Tonghuashun K-line serves this Shanghai/Shenzhen symbol."""
    if secid.market not in (MarketType.SH, MarketType.SZ):
        return False
    code = secid.code
    if len(code) != 6 or not code.isdigit():
        return False
    return not (secid.market is MarketType.SZ and code.startswith(_UNSUPPORTED_SZ_PREFIXES))


def supports_kline(secid: SecID, period: Period, adjust: Adjust) -> bool:
    """Support Shanghai/Shenzhen stocks, ETFs and indices via Tonghuashun."""
    if not _is_supported_symbol(secid):
        return False
    if Period(period) not in _THS_PERIOD_MAP:
        return False
    return not (_is_index(secid) and Adjust(adjust) is not Adjust.NONE)


async def fetch_kline(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:

    period = Period(period)
    adjust = Adjust(adjust)
    period_key = _THS_PERIOD_MAP.get(period)
    if period_key is None:
        raise InvalidInputError(f"Tonghuashun does not support period {period}.")
    if _is_index(secid) and adjust is not Adjust.NONE:
        raise InvalidInputError("Tonghuashun indices only support unadjusted bars.")
    ths_code, market_id = _ths_symbol(secid)
    now_ms = int(DateTime.now(CN_TZ).timestamp() * 1000)
    payload = await post_json(
        THS_KLINE_URL,
        {
            "code_list": [{"codes": [ths_code], "market": market_id}],
            "data_fields": list(THS_DATA_FIELDS),
            "trade_class": "intraday",
            "time_period": period_key,
            "trade_date": -1,
            "begin_time": 0,
            "end_time": now_ms - 1,
            "adjust_type": _THS_ADJUST_MAP[adjust],
        },
        headers={"Referer": THS_KLINE_REFERER},
    )
    if payload.get("status_code") != 0 or not isinstance(payload.get("data"), dict):
        raise SourcePayloadError(
            f"Tonghuashun K-line request failed for {label!r}: {str(payload)[:160]}"
        )
    quote_data = payload["data"].get("quote_data")
    if not isinstance(quote_data, list) or not quote_data:
        raise SourcePayloadError(f"no Tonghuashun K-line data for {label!r}.")
    series = quote_data[0]
    if not isinstance(series, dict):
        raise SourcePayloadError(f"Tonghuashun returned malformed K-line data for {label!r}.")
    if str(series.get("code")) != ths_code or str(series.get("market")) != market_id:
        raise SourcePayloadError(
            f"Tonghuashun returned {series.get('market')}:{series.get('code')} "
            f"for {label!r} instead of {market_id}:{ths_code}."
        )
    if series.get("data_fields") != list(THS_DATA_FIELDS):
        raise SourcePayloadError(
            f"Tonghuashun K-line columns changed for {label!r}: {series.get('data_fields')}"
        )
    values = series.get("value")
    if not isinstance(values, list) or not values:
        raise SourcePayloadError(f"no Tonghuashun K-line bars for {label!r}.")

    is_index = _is_index(secid)
    rows: list[KlineBar] = []
    previous_close: float | None = None
    previous_stamp: DateTime | None = None
    for item in values:
        if not isinstance(item, (list, tuple)) or len(item) != 7:
            raise SourcePayloadError(
                f"Tonghuashun K-line row changed for {label!r}: {str(item)[:120]}"
            )
        stamp_value = parse_int(item[0])
        if stamp_value is None or stamp_value <= 0:
            raise SourcePayloadError(f"Tonghuashun K-line timestamp invalid for {label!r}.")
        stamp = DateTime.fromtimestamp(stamp_value / 1000, CN_TZ).replace(tzinfo=None)
        if previous_stamp is not None and stamp <= previous_stamp:
            raise SourcePayloadError(
                f"Tonghuashun K-line timestamps are not increasing for {label!r}."
            )
        previous_stamp = stamp
        open_ = parse_float(item[1])
        high = parse_float(item[2])
        low = parse_float(item[3])
        close = parse_float(item[4])
        volume_shares = parse_float(item[5])
        amount = parse_float(item[6])
        if close is None or open_ is None or high is None or low is None:
            continue
        change = round(close - previous_close, 4) if previous_close is not None else None
        change_ratio = (
            round(close / previous_close - 1, 6) if previous_close not in (None, 0) else None
        )
        amplitude = (
            round((high - low) / previous_close, 6) if previous_close not in (None, 0) else None
        )
        volume = (
            round(volume_shares)
            if volume_shares is not None and is_index
            else round(volume_shares / 100)
            if volume_shares is not None
            else 0
        )
        rows.append(
            KlineBar(
                timestamp=normalize_timestamp(stamp.isoformat(), period),
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
                amount=amount,
                amplitude=amplitude,
                change_ratio=change_ratio,
                change=change,
                turnover_rate=None,
            )
        )
        previous_close = close

    if limit > 0:
        rows = rows[-limit:]
    if not rows:
        raise SourcePayloadError(f"no usable Tonghuashun K-line rows for {label!r}.")
    if any(
        value is not None and value <= 0
        for row in rows
        for value in (row.open, row.high, row.low, row.close)
    ):
        if adjust is Adjust.FORWARD:
            repaired = await _repair_forward_rows(secid, period, limit, label, rows)
            if repaired is not None:
                rows = repaired
        if any(
            value is not None and value <= 0
            for row in rows
            for value in (row.open, row.high, row.low, row.close)
        ):
            raise SourcePayloadError(
                f"Tonghuashun adjusted K-line for {label!r} contains non-positive prices; "
                "use unadjusted bars and another adjustment source."
            )

    return {
        "symbol_code": secid.code,
        "name": None,
        "bars": rows,
        "source": SOURCE_KEY,
        "estimated_amount": False,
    }


async def _repair_forward_rows(
    secid: SecID,
    period: Period,
    limit: int,
    label: str,
    failing_rows: list[KlineBar],
) -> list[KlineBar] | None:
    """Rebuild forward-adjusted bars multiplicatively from the backward series.

    Tonghuashun's forward adjustment is additive in dividend terms, so for
    long histories with large payouts old prices can go non-positive. Backward
    prices stay positive; rescaling them by (latest raw close / latest backward
    close) yields a positive forward-adjusted series anchored at the latest raw
    close. Returns ``None`` when the repair is not applicable.
    """
    try:
        backward = await fetch_kline(secid, period, Adjust.BACKWARD, limit, label)
        raw = await fetch_kline(secid, period, Adjust.NONE, 1, label)
    except GoldenDuckieError:
        return None
    backward_bars = list(backward["bars"])
    raw_bars = list(raw["bars"])
    if not backward_bars or not raw_bars:
        return None
    raw_latest = raw_bars[-1].close
    backward_latest = backward_bars[-1].close
    if raw_latest is None or raw_latest == 0 or backward_latest is None or backward_latest <= 0:
        return None
    factor = raw_latest / backward_latest
    out: list[KlineBar] = []
    previous_close: float | None = None
    for bar in backward_bars:
        if bar.open is None or bar.high is None or bar.low is None or bar.close is None:
            continue
        close = round(bar.close * factor, 4)
        change = round(close - previous_close, 4) if previous_close is not None else None
        change_ratio = round(close / previous_close - 1, 6) if previous_close is not None else None
        out.append(
            replace(
                bar,
                open=round(bar.open * factor, 4),
                high=round(bar.high * factor, 4),
                low=round(bar.low * factor, 4),
                close=close,
                change=change,
                change_ratio=change_ratio,
            )
        )
        previous_close = close
    if not out:
        return None
    if any(
        value is not None and value <= 0
        for row in out
        for value in (row.open, row.high, row.low, row.close)
    ):
        return None
    return out


__all__ = ["fetch_kline", "supports_kline"]
