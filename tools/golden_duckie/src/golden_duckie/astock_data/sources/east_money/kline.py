"""Provider module."""

from __future__ import annotations

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import KlineBar
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.parse import (
    normalize_timestamp,
    parse_float,
    parse_int,
    parse_percent_ratio,
    parse_str,
)
from golden_duckie.core.types import Adjust, Period, SecID

from . import transport
from .common import (
    _ADJUST_FQT,
    _KLINE_FIELDS1,
    _KLINE_FIELDS2,
    _KLINE_HOST,
    _KLINE_PATH,
    _PERIOD_KLT,
    SOURCE_KEY,
)


def _parse_bar(line: object, period: Period) -> KlineBar | None:
    """Parse one EastMoney comma-joined K-line line into a bar."""
    parts = str(line).split(",")
    if len(parts) < 7:
        return None
    return KlineBar(
        timestamp=normalize_timestamp(parts[0], period),
        open=parse_float(parts[1]),
        high=parse_float(parts[3]),
        low=parse_float(parts[4]),
        close=parse_float(parts[2]),
        volume=parse_int(parts[5]),
        amount=parse_float(parts[6]),
        amplitude=parse_percent_ratio(parts[7], 6) if len(parts) > 7 else None,
        change_ratio=parse_percent_ratio(parts[8], 6) if len(parts) > 8 else None,
        change=parse_float(parts[9]) if len(parts) > 9 else None,
        turnover_rate=parse_percent_ratio(parts[10], 6) if len(parts) > 10 else None,
    )


async def fetch_kline(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:
    """Request raw K-line data from EastMoney."""

    period = Period(period)
    adjust = Adjust(adjust)
    klt = _PERIOD_KLT[period]
    fqt = _ADJUST_FQT[adjust]

    body = await transport._get_json(
        f"{_KLINE_HOST}/{_KLINE_PATH}",
        {
            "secid": str(secid),
            "klt": str(klt),
            "fqt": str(fqt),
            "end": "20500101",
            "lmt": str(limit),
            "fields1": _KLINE_FIELDS1,
            "fields2": _KLINE_FIELDS2,
        },
    )
    data = body.get("data")
    if not isinstance(data, dict) or not data:
        raise SourcePayloadError(
            f"no K-line data for {label!r} (secid {secid}); "
            "the code may be delisted or the period unsupported."
        )
    raw_klines = data.get("klines")
    rows = [
        row
        for line in (raw_klines if isinstance(raw_klines, list) else [])
        if (row := _parse_bar(line, period)) is not None
    ]
    return {
        "symbol_code": parse_str(data.get("code")),
        "name": parse_str(data.get("name")),
        "bars": rows,
        "source": SOURCE_KEY,
        "estimated_amount": False,
    }
