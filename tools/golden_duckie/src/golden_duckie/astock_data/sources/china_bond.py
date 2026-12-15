"""ChinaBond (中央结算公司) official treasury yield curve source.

The official treasury curve has 3M/6M/1Y/3Y/5Y/7Y/10Y/30Y tenors (no 2Y),
so y2 and spread stay None; the 10Y point is the risk-free input.
"""

import re
from dataclasses import dataclass
from datetime import date as Date
from datetime import timedelta as TimeDelta
from urllib.parse import urlencode

from golden_duckie.astock_data.models import TreasuryYield, TreasuryYieldPoint
from golden_duckie.core.errors import (
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import get_date_cn, parse_percent_ratio, parse_source_date

# Source-specific identifiers; module name intentionally matches the provider.

SOURCE_KEY: str = "china_bond"
SOURCE_NAME: str = "中债"
_CHINA_BOND_HISTORY_URL: str = "https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery"
_CHINA_BOND_REFERER: str = "https://yield.chinabond.com.cn/"
_CHINA_BOND_TREASURY_CURVE: str = "hzsylqx"
_CHINA_BOND_HEADER: tuple[str, ...] = (
    "曲线名称",
    "日期",
    "3月",
    "6月",
    "1年",
    "3年",
    "5年",
    "7年",
    "10年",
    "30年",
)
_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S)
_TAG_RE = re.compile(r"<[^>]+>|\s+")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


@dataclass(frozen=True, slots=True)
class _ChinaBondYieldRow:
    """One day of the official China treasury curve (decimal ratios)."""

    date: Date
    y5: float | None
    y10: float
    y30: float | None


def _parse_china_bond_html(html: str, *, start: Date, end: Date) -> list[_ChinaBondYieldRow]:
    """Parse the official ChinaBond history table into typed rows."""
    text = _COMMENT_RE.sub("", html)
    tables = text.split("<table")
    if len(tables) < 2:
        raise SourcePayloadError("ChinaBond response did not contain the yield table.")
    table_rows = _ROW_RE.findall(tables[-1])
    cells = [[_TAG_RE.sub("", cell) for cell in _CELL_RE.findall(row)] for row in table_rows]
    if not cells or tuple(cells[0]) != _CHINA_BOND_HEADER:
        raise SourcePayloadError("ChinaBond yield table header changed.")
    rows: list[_ChinaBondYieldRow] = []
    for cells_row in cells[1:]:
        if len(cells_row) != len(_CHINA_BOND_HEADER):
            raise SourcePayloadError(f"ChinaBond yield row has wrong column count: {cells_row}")
        day = parse_source_date(cells_row[1])
        if day is None or day < start or day > end:
            continue
        y10 = parse_percent_ratio(cells_row[8], 6)
        if y10 is None:
            continue
        rows.append(
            _ChinaBondYieldRow(
                date=day,
                y5=parse_percent_ratio(cells_row[6], 6),
                y10=y10,
                y30=parse_percent_ratio(cells_row[9], 6),
            )
        )
    return rows


async def _fetch_china_bond_chunk(start: Date, end: Date) -> list[_ChinaBondYieldRow]:
    query = urlencode(
        {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "gjqx": "0",
            "qxId": _CHINA_BOND_TREASURY_CURVE,
            "locale": "zh_CN",
        }
    )
    html = await get_text(
        f"{_CHINA_BOND_HISTORY_URL}?{query}",
        referer=_CHINA_BOND_REFERER,
    )
    return _parse_china_bond_html(html, start=start, end=end)


async def _fetch_treasury_curve(
    start_date: Date, end_date: Date | None = None
) -> list[_ChinaBondYieldRow]:
    """Fetch daily treasury curve rows in [start_date, end_date], oldest first."""
    end = end_date or get_date_cn()
    if start_date > end:
        raise InvalidInputError("ChinaBond start_date must not be after end_date.")
    first = max(start_date, Date(2006, 3, 1))
    rows_by_date: dict[Date, _ChinaBondYieldRow] = {}
    cursor = first
    while cursor <= end:
        stop = min(cursor + TimeDelta(days=359), end)
        for row in await _fetch_china_bond_chunk(cursor, stop):
            rows_by_date[row.date] = row
        cursor = stop + TimeDelta(days=1)
    return [rows_by_date[day] for day in sorted(rows_by_date)]


async def fetch_treasury_yield() -> TreasuryYield:
    """Latest official China treasury curve points (10Y available, 2Y absent)."""
    today = get_date_cn()
    rows = await _fetch_treasury_curve(today - TimeDelta(days=60), today)
    if not rows:
        raise SourcePayloadError("no ChinaBond treasury yield data.")
    latest = rows[-1]
    return TreasuryYield(
        ok=True,
        source=SOURCE_KEY,
        date=latest.date,
        y2=None,
        y5=latest.y5,
        y10=latest.y10,
        y30=latest.y30,
        spread_10y_2y=None,
    )


async def fetch_yield_history(
    start_date: Date | None = None, end_date: Date | None = None
) -> list[TreasuryYieldPoint]:
    """Historical official China 10Y treasury yields, oldest first."""
    end = end_date or get_date_cn()
    first = start_date or Date(2006, 3, 1)
    rows = await _fetch_treasury_curve(first, end)
    return [TreasuryYieldPoint(date=row.date, y10=row.y10) for row in rows]


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "fetch_treasury_yield",
    "fetch_yield_history",
]
