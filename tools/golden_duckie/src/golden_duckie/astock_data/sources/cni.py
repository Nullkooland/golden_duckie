"""CNI (国证指数) official index daily K-line source.

CNI publishes Shenzhen/China-securities indices such as 399001/399006 and
980xxx series, returning full daily OHLCV history; volume/amount units are
normalized to shares and CNY.
"""

from __future__ import annotations

from datetime import timedelta as TimeDelta

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import KlineBar
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError
from golden_duckie.core.http import get_json
from golden_duckie.core.parse import (
    get_date_cn,
    normalize_timestamp,
    parse_float,
    parse_percent_ratio,
)
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

SOURCE_KEY: str = "cni"
SOURCE_NAME: str = "国证指数"
CNI_INDEX_URL: str = "https://hq.cnindex.com.cn/market/market/getIndexDailyDataWithDataFormat"
_CNI_REFERER: str = "https://www.cnindex.com.cn/"
CNI_FIELDS: tuple[str, ...] = (
    "timestamp",
    "current",
    "high",
    "open",
    "low",
    "close",
    "chg",
    "percent",
    "amount",
    "volume",
    "avg",
)


def supports_kline(secid: SecID, period: Period, adjust: Adjust) -> bool:
    """Support CNI-published Shenzhen/CNI index daily unadjusted bars."""
    if Period(period) is not Period.DAILY or Adjust(adjust) is not Adjust.NONE:
        return False
    return (
        secid.market is MarketType.SZ
        and len(secid.code) == 6
        and secid.code.startswith(("399", "980"))
    )


async def fetch_index_kline(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:

    period = Period(period)
    adjust = Adjust(adjust)
    if not supports_kline(secid, period, adjust):
        raise InvalidInputError(
            f"CNI official index daily bars do not support {label!r} ({secid})."
        )
    today = get_date_cn()
    span = max(limit * 2, 30) if limit > 0 else 3650
    first = today - TimeDelta(days=span)
    payload = await get_json(
        CNI_INDEX_URL,
        params={
            "indexCode": secid.code,
            "startDate": first.isoformat(),
            "endDate": today.isoformat(),
            "frequency": "day",
        },
        headers={"Referer": _CNI_REFERER},
    )
    data = payload.get("data")
    if payload.get("code") != 200 or not isinstance(data, dict):
        raise SourcePayloadError(
            f"CNI index API returned an error for {label!r}: {str(payload)[:160]}"
        )
    fields = data.get("item")
    if tuple(fields) != CNI_FIELDS:
        raise SourcePayloadError(f"CNI index daily columns changed for {label!r}: {fields}")
    if str(data.get("indexCode")) != secid.code:
        raise SourcePayloadError(
            f"CNI returned {data.get('indexCode')} instead of {secid.code} for {label!r}."
        )
    rows: list[KlineBar] = []
    for values in data.get("data") or []:
        if not isinstance(values, list) or len(values) != len(CNI_FIELDS):
            raise SourcePayloadError(
                f"CNI index daily row format changed for {label!r}: {str(values)[:120]}"
            )
        rec = dict(zip(CNI_FIELDS, values, strict=True))
        raw_date = str(rec.get("timestamp") or "")[:10]
        if len(raw_date) != 10:
            raise SourcePayloadError(f"CNI returned an invalid date for {label!r}: {raw_date!r}")
        day = normalize_timestamp(raw_date, Period.DAILY)
        if day < first or day > today:
            continue
        close = parse_float(rec.get("close"))
        if close is None:
            raise SourcePayloadError(f"CNI index close missing for {label!r} on {raw_date}.")
        percent = rec.get("percent")
        percent_text = percent.rstrip("%") if isinstance(percent, str) else percent
        volume_value = parse_float(rec.get("volume"))
        amount_value = parse_float(rec.get("amount"))
        rows.append(
            KlineBar(
                timestamp=day,
                open=parse_float(rec.get("open")),
                high=parse_float(rec.get("high")),
                low=parse_float(rec.get("low")),
                close=close,
                volume=round(volume_value * 1e6) if volume_value is not None else None,
                amount=amount_value * 1e8 if amount_value is not None else None,
                amplitude=None,
                change_ratio=parse_percent_ratio(percent_text, 6),
                change=parse_float(rec.get("chg")),
                turnover_rate=None,
            )
        )
    if not rows:
        raise SourcePayloadError(f"no usable CNI official daily rows for {label!r}.")
    rows.sort(key=lambda row: str(row.timestamp))
    if limit > 0:
        rows = rows[-limit:]
    if any(
        value is not None and value <= 0
        for row in rows
        for value in (row.open, row.high, row.low, row.close)
    ):
        raise SourcePayloadError(f"CNI index returned non-positive prices for {label!r}.")
    name = str(data.get("indexName")) if data.get("indexName") else None
    return {
        "symbol_code": secid.code,
        "name": name,
        "bars": rows,
        "source": SOURCE_KEY,
        "estimated_amount": False,
    }


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "fetch_index_kline",
    "supports_kline",
]
