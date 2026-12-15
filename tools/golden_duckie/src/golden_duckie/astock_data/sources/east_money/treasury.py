"""Provider module."""

from __future__ import annotations

from datetime import date as Date
from typing import Any

from golden_duckie.astock_data.models import (
    TreasuryYield,
    TreasuryYieldPoint,
)
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.parse import (
    parse_float,
    parse_percent_ratio,
    parse_source_date,
)

from . import transport
from .common import (
    _CN2Y_FIELD,
    _CN5Y_FIELD,
    _CN10Y_FIELD,
    _CN30Y_FIELD,
    _CN_SPREAD_10Y_2Y_FIELD,
    _LEGACY_DATACENTER_HOST,
    _LEGACY_DATACENTER_PATH,
    _TREASURY_YIELD_REPORT,
    _TREASURY_YIELD_TOKEN,
    _US10Y_FIELD,
    DATACENTER_SOURCE,
)


async def _fetch_treasury_yield_rows(*, page: int = 1, page_size: int = 5) -> list[dict[str, Any]]:
    """Recent rows of the EastMoney China/US treasury yield report (legacy host)."""
    body = await transport._get_json(
        f"{_LEGACY_DATACENTER_HOST}/{_LEGACY_DATACENTER_PATH}",
        {
            "type": _TREASURY_YIELD_REPORT,
            "sty": "ALL",
            "st": "SOLAR_DATE",
            "sr": "-1",
            "token": _TREASURY_YIELD_TOKEN,
            "p": str(page),
            "ps": str(page_size),
        },
    )
    result = body.get("result")
    rows = result.get("data") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


async def fetch_us_treasury_yield_latest() -> float | None:
    """Latest non-null US 10Y treasury yield from EastMoney datacenter."""
    for row in await _fetch_treasury_yield_rows():
        value = parse_percent_ratio(row.get(_US10Y_FIELD), 6)
        if value is not None:
            return value
    return None


async def fetch_cn_treasury_yield() -> TreasuryYield:
    """Latest China government bond curve (2/5/10/30Y, decimal ratios) from datacenter."""
    rows = await _fetch_treasury_yield_rows()
    row = next((item for item in rows if parse_float(item.get(_CN10Y_FIELD)) is not None), None)
    if row is None:
        raise SourcePayloadError("no China treasury yield data.")
    return TreasuryYield(
        ok=True,
        source=DATACENTER_SOURCE,
        date=parse_source_date(row.get("SOLAR_DATE")),
        y2=parse_percent_ratio(row.get(_CN2Y_FIELD), 6),
        y5=parse_percent_ratio(row.get(_CN5Y_FIELD), 6),
        y10=parse_percent_ratio(row.get(_CN10Y_FIELD), 6),
        y30=parse_percent_ratio(row.get(_CN30Y_FIELD), 6),
        spread_10y_2y=parse_percent_ratio(row.get(_CN_SPREAD_10Y_2Y_FIELD), 6),
    )


async def fetch_cn_treasury_yield_history(
    start_date: Date | None = None, *, max_num_pages: int = 20
) -> list[TreasuryYieldPoint]:
    """Fetch historical CN 10Y yields (oldest -> newest), paging the legacy report."""
    points: dict[Date, float] = {}
    for page in range(1, max_num_pages + 1):
        rows = await _fetch_treasury_yield_rows(page=page, page_size=500)
        if not rows:
            break
        oldest: Date | None = None
        for row in rows:
            when = parse_source_date(row.get("SOLAR_DATE"))
            value = parse_percent_ratio(row.get(_CN10Y_FIELD), 6)
            if when is None:
                continue
            if oldest is None or when < oldest:
                oldest = when
            if value is not None and when not in points:
                points[when] = value
        if len(rows) < 500:
            break
        if start_date is not None and oldest is not None and oldest <= start_date:
            break
    if start_date is not None:
        points = {d: v for d, v in points.items() if d >= start_date}
    return [TreasuryYieldPoint(date=d, y10=points[d]) for d in sorted(points)]
