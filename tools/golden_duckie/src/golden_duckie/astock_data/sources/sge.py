"""Shanghai Gold Exchange (SGE) official daily history.

``GET /graph/Dailyhq?instid=<contract>`` is the chart behind the
``/sjzx/mrhq`` page (每日行情): the full daily history of one contract since
2016-12-19, as ``{"time": [[date, open, close, low, high], ...]}`` — note that
**close comes before low**.

SGE's close is the official settlement close for the contracts it covers.

Spot contracts have no volume or turnover, and SGE publishes no intraday bars,
so this source serves daily bars only.
"""

from __future__ import annotations

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.models import KlineBar, SGEBar
from golden_duckie.core.errors import (
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.http import DEFAULT_HEADERS, get_json
from golden_duckie.core.parse import parse_float, parse_source_date
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

_SGE_HOST: str = "https://www.sge.com.cn"
SOURCE_KEY: str = "sge"
SOURCE_NAME: str = "上海黄金交易所"
_SGE_CHART_PATH: str = "graph/Dailyhq"
_SGE_REFERER: str = "https://www.sge.com.cn/sjzx/mrhq"
# secid -> SGE instid
SGE_INSTRUMENTS: dict[SecID, str] = {
    SecID(MarketType.SGE, "SHAU"): "Au99.99",
}

_SGE_HEADERS: dict[str, str] = {
    "User-Agent": DEFAULT_HEADERS["User-Agent"],
    "Referer": _SGE_REFERER,
    "Accept": "application/json, text/javascript, */*; q=0.01",
}


async def fetch_gold_bars(instrument_id: str) -> list[SGEBar]:
    """Full daily history of one SGE contract (since 2016-12-19)."""
    payload = await get_json(
        f"{_SGE_HOST}/{_SGE_CHART_PATH}",
        params={"instid": instrument_id},
        headers=_SGE_HEADERS,
    )
    items = payload.get("time")
    if not isinstance(items, list) or not items:
        raise SourcePayloadError(f"no SGE history for {instrument_id!r}.")

    bars: list[SGEBar] = []
    for item in items:
        # [date, open, close, low, high]
        if not isinstance(item, list) or len(item) < 5:
            continue
        day = parse_source_date(item[0])
        open_ = parse_float(item[1])
        close = parse_float(item[2])
        low = parse_float(item[3])
        high = parse_float(item[4])
        if day is None or open_ is None or close is None or low is None or high is None:
            continue
        bars.append(SGEBar(date=day, open=open_, high=high, low=low, close=close))
    if not bars:
        raise SourcePayloadError(f"no usable SGE history rows for {instrument_id!r}.")
    return bars


async def fetch_kline(
    secid: SecID,
    period: Period,
    _adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:
    """K-line payload for the shared ``_fetch_bars`` contract, from SGE history."""
    period = Period(period)
    if period is not Period.DAILY:
        raise InvalidInputError("SGE supports daily bars only.")
    instrument_id = SGE_INSTRUMENTS.get(secid)
    if instrument_id is None:
        raise InvalidInputError(f"SGE has no mapping for {secid}.")

    bars = await fetch_gold_bars(instrument_id)
    if limit < len(bars):
        bars = bars[-limit:]

    rows: list[KlineBar] = []
    prev: float | None = None
    for bar in bars:
        if bar.close is None or bar.open is None or bar.high is None or bar.low is None:
            continue
        change = round(bar.close - prev, 4) if prev is not None else None
        change_ratio = round(bar.close / prev - 1, 6) if prev is not None and prev != 0 else None
        amplitude = (
            round((bar.high - bar.low) / prev, 6) if prev is not None and prev != 0 else None
        )
        rows.append(
            KlineBar(
                timestamp=bar.date,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=0,
                amount=None,
                amplitude=amplitude,
                change_ratio=change_ratio,
                change=change,
                turnover_rate=None,
            )
        )
        prev = bar.close

    if not rows:
        raise SourcePayloadError(f"no usable SGE K-line rows for {label!r}.")
    return {
        "symbol_code": instrument_id,
        "name": None,
        "bars": rows,
        "source": SOURCE_KEY,
        "estimated_amount": False,
    }


__all__ = [
    "SGE_INSTRUMENTS",
    "fetch_gold_bars",
    "fetch_kline",
]
