"""OTC fund NAV helpers from EastMoney's 天天基金 pingzhongdata."""

import json
import re
from datetime import date as Date
from datetime import datetime as DateTime
from typing import Any

from golden_duckie.astock_data.identifiers import ensure_fund_secid
from golden_duckie.astock_data.models import FundNavPoint
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import CN_TZ, parse_float, parse_percent_ratio
from golden_duckie.core.types import SecID

from .common import _FUND_HOST, _FUND_JS_PATH, _FUND_REFERER


def _parse_millisecond_date(value: object) -> Date | None:
    timestamp = parse_float(value)
    if timestamp is None or timestamp <= 0:
        return None
    try:
        return DateTime.fromtimestamp(timestamp / 1000, tz=CN_TZ).date()
    except OverflowError, OSError, ValueError:
        return None


def _parse_fund_javascript_array(text: str, name: str) -> list[Any]:
    match = re.search(rf"var\s+{re.escape(name)}\s*=\s*(\[.*?\])\s*;", text, re.DOTALL)
    if not match:
        return []
    try:
        value = json.loads(match.group(1))
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _parse_fund_javascript_name(text: str) -> str | None:
    match = re.search(r'var\s+fS_name\s*=\s*"([^"]*)"', text)
    if match is None:
        return None
    value = match.group(1)
    return value if isinstance(value, str) else None


async def fetch_nav_history(secid: SecID) -> tuple[str | None, list[FundNavPoint]]:
    """Fetch the full unit-NAV history (not truncated by result days)."""
    fund_code = ensure_fund_secid(secid).code
    url = f"{_FUND_HOST}/{_FUND_JS_PATH.format(code=fund_code)}"
    text = await get_text(url, referer=_FUND_REFERER)
    raw = _parse_fund_javascript_array(text, "Data_netWorthTrend")
    if not raw:
        raise SourcePayloadError(
            f"no unit-NAV history for fund {fund_code}; the code may be a "
            "money-market fund or not an OTC open-end fund."
        )

    cum_raw = _parse_fund_javascript_array(text, "Data_ACWorthTrend")
    cumulative: dict[Date, float] = {}
    for item in cum_raw:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            day = _parse_millisecond_date(item[0])
            value = parse_float(item[1])
            if day and value is not None:
                cumulative[day] = round(value, 4)

    history: list[FundNavPoint] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        day = _parse_millisecond_date(item.get("x"))
        nav = parse_float(item.get("y"))
        if day is None or nav is None:
            continue
        history.append(
            FundNavPoint(
                date=day,
                nav=round(nav, 4),
                cum_nav=cumulative.get(day),
                daily_return=parse_percent_ratio(item.get("equityReturn")),
            )
        )
    if not history:
        raise SourcePayloadError(f"no usable NAV rows for fund {fund_code}.")
    history.sort(key=lambda row: row.date)
    return _parse_fund_javascript_name(text), history


FUND_SOURCE_KEY: str = "fund"
FUND_SOURCE_NAME: str = "天天基金 · 开放式基金净值"
_UNIT_CNY_FUND: str = "元/份"
