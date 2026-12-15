"""CSI (中证指数公司) official index daily K-line and rolling PE source.

The official publisher endpoint covers 沪深300 / 中证 series / 上证 series and
also exposes daily rolling PE; K-line responses carry price/volume fields only.
"""

from __future__ import annotations

import re
from datetime import date as Date
from datetime import timedelta as TimeDelta

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import IndexPePoint, KlineBar
from golden_duckie.core.errors import (
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.http import get_json
from golden_duckie.core.parse import (
    get_date_cn,
    normalize_timestamp,
    parse_float,
    parse_percent_ratio,
)
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

SOURCE_KEY: str = "csi"
SOURCE_NAME: str = "中证指数"
CSI_INDEX_URL: str = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
_CSI_REFERER: str = "https://www.csindex.com.cn/"


def supports_kline(secid: SecID, period: Period, adjust: Adjust) -> bool:
    """Support CSI-published Shanghai/CSI index daily unadjusted bars."""
    if Period(period) is not Period.DAILY or Adjust(adjust) is not Adjust.NONE:
        return False
    if secid.market is MarketType.SH and secid.code.startswith("000") and len(secid.code) == 6:
        return True
    return secid.market is MarketType.CSI and len(secid.code) == 6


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
            f"CSI official index daily bars do not support {label!r} ({secid})."
        )
    today = get_date_cn()
    span = max(limit * 2, 30) if limit > 0 else 3650
    first = today - TimeDelta(days=span)
    earlier = first - TimeDelta(days=15)
    payload = await get_json(
        CSI_INDEX_URL,
        params={
            "indexCode": secid.code,
            "startDate": earlier.strftime("%Y%m%d"),
            "endDate": today.strftime("%Y%m%d"),
        },
        headers={"Referer": _CSI_REFERER},
    )
    if str(payload.get("code")) != "200":
        raise SourcePayloadError(
            f"CSI index API returned an error for {label!r}: {str(payload)[:160]}"
        )
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        raise SourcePayloadError(f"no CSI official daily data for {label!r}.")
    rows: list[KlineBar] = []
    name: str | None = None
    for rec in data:
        if not isinstance(rec, dict):
            continue
        if str(rec.get("indexCode")) != secid.code:
            raise SourcePayloadError(
                f"CSI returned {rec.get('indexCode')} instead of {secid.code} for {label!r}."
            )
        raw_date = str(rec.get("tradeDate") or "")
        if len(raw_date) != 8 or not raw_date.isdigit():
            continue
        day = normalize_timestamp(f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}", Period.DAILY)
        if day < first or day > today:
            continue
        close = parse_float(rec.get("close"))
        if close is None:
            raise SourcePayloadError(f"CSI index close missing for {label!r} on {raw_date}.")
        amount_value = parse_float(rec.get("tradingValue"))
        volume_value = parse_float(rec.get("tradingVol"))
        rows.append(
            KlineBar(
                timestamp=day,
                open=parse_float(rec.get("open")),
                high=parse_float(rec.get("high")),
                low=parse_float(rec.get("low")),
                close=close,
                volume=round(volume_value) if volume_value is not None else None,
                amount=amount_value * 1e8 if amount_value is not None else None,
                amplitude=None,
                change_ratio=parse_percent_ratio(rec.get("changePct"), 6),
                change=parse_float(rec.get("change")),
                turnover_rate=None,
            )
        )
        name = name or (str(rec.get("indexNameCn")) if rec.get("indexNameCn") else None)
    if not rows:
        raise SourcePayloadError(f"no usable CSI official daily rows for {label!r}.")
    rows.sort(key=lambda row: str(row.timestamp))
    if limit > 0:
        rows = rows[-limit:]
    if any(
        value is not None and value <= 0
        for row in rows
        for value in (row.open, row.high, row.low, row.close)
    ):
        raise SourcePayloadError(f"CSI index returned non-positive prices for {label!r}.")
    return {
        "symbol_code": secid.code,
        "name": name,
        "bars": rows,
        "source": SOURCE_KEY,
        "estimated_amount": False,
    }


async def fetch_index_pe_history(
    index_code: str,
    *,
    start_date: Date,
    end_date: Date | None = None,
) -> list[IndexPePoint]:
    """Daily CSI index rolling PE (TTM) history from the official endpoint."""
    code = index_code.strip().upper()
    if re.fullmatch(r"[0-9A-Z]{6}", code) is None:
        raise InvalidInputError(f"invalid CSI index code: {index_code!r}")
    today = get_date_cn()
    last = end_date or today
    if start_date > last:
        raise InvalidInputError("CSI PE start_date must not be after end_date.")
    earlier = start_date - TimeDelta(days=15)
    payload = await get_json(
        CSI_INDEX_URL,
        params={
            "indexCode": code,
            "startDate": earlier.strftime("%Y%m%d"),
            "endDate": last.strftime("%Y%m%d"),
        },
        headers={"Referer": _CSI_REFERER},
    )
    if str(payload.get("code")) != "200":
        raise SourcePayloadError(
            f"CSI index PE API returned an error for {code}: {str(payload)[:160]}"
        )
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        raise SourcePayloadError(f"no CSI official PE data for {code}.")
    rows: dict[Date, IndexPePoint] = {}
    for rec in data:
        if not isinstance(rec, dict):
            continue
        if str(rec.get("indexCode")) != code:
            raise SourcePayloadError(
                f"CSI returned {rec.get('indexCode')} instead of {code} for PE history."
            )
        raw_date = str(rec.get("tradeDate") or "")
        if len(raw_date) != 8 or not raw_date.isdigit():
            continue
        try:
            day = Date.fromisoformat(f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}")
        except ValueError:
            continue
        if day < start_date or day > last:
            continue
        rows[day] = IndexPePoint(
            date=day,
            pe_ttm=parse_float(rec.get("peg")),
            close=parse_float(rec.get("close")),
        )
    if not rows:
        raise SourcePayloadError(f"no CSI official PE rows for {code} in {start_date}..{last}.")
    return [rows[day] for day in sorted(rows)]


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "fetch_index_kline",
    "fetch_index_pe_history",
    "supports_kline",
]
