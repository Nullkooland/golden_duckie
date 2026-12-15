"""Jisilu ETF / QDII premium-discount data.

Jisilu's public list endpoints return the first 20 rows to guests and expose
the total row count in ``warn``. Set ``JSL_COOKIE`` to the browser cookie for
full-list access. The response is cached briefly because the list changes
intraday and the endpoint is rate-sensitive.
"""

import os
import re
import time
from dataclasses import dataclass
from datetime import datetime as DateTime
from typing import Any

from golden_duckie.astock_data.models import (
    ETFKind,
    ETFPremiumDiscountRecord,
    FundCode,
    PremiumSource,
)
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.http import get_json
from golden_duckie.core.parse import parse_int, parse_percent_ratio, parse_source_date

SOURCE_KEY: str = "jisilu"
SOURCE_NAME: str = "集思录"

_JSL_HOST: str = "https://www.jisilu.cn"
_JSL_REFERER: str = f"{_JSL_HOST}/"
_JSL_ETF_PATH: str = "data/etf/etf_list/"
_JSL_QDII_PATH: str = "data/qdii/qdii_list/"
_JSL_HEADERS: dict[str, str] = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Referer": _JSL_REFERER,
}
_JSL_COOKIE_ENV: str = "JSL_COOKIE"
_JSL_CACHE_SECONDS: float = 30.0
_TOTAL_PATTERN: re.Pattern[str] = re.compile(r"共有\s*(\d+)\s*条记录")
_FUND_ID_PATTERN: re.Pattern[str] = re.compile(r"\d{6}")

_CACHE: dict[ETFKind, tuple[float, dict[str, Any]]] = {}


@dataclass(frozen=True, slots=True)
class PremiumDiscountList:
    """Parsed raw list payload plus source list metadata."""

    funds: list[ETFPremiumDiscountRecord]
    warn: str | None
    num_funds_total: int | None


def _parse_number(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace("%", "").replace(",", "")
    if text in {"", "-", "--", "N/A", "null"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _as_of(cell: dict[str, Any]) -> DateTime | None:
    day = parse_source_date(cell.get("price_dt") or cell.get("last_dt"))
    clock = str(cell.get("last_time") or "").strip()
    if day is None or not clock:
        return None
    try:
        return DateTime.fromisoformat(f"{day.isoformat()}T{clock}")
    except ValueError:
        return None


def _premium_discount(
    cell: dict[str, Any],
) -> tuple[float | None, PremiumSource | None]:
    for source, key in (
        (PremiumSource.IOPV, "iopv_discount_rt"),
        (PremiumSource.DISCOUNT, "discount_rt"),
        (PremiumSource.NAV, "nav_discount_rt"),
    ):
        value = _parse_number(cell.get(key))
        if value is not None:
            return round(value / 100, 4), source
    price = _parse_number(cell.get("price"))
    nav = _parse_number(cell.get("fund_nav"))
    if price is not None and nav not in (None, 0):
        return round(price / nav - 1, 4), PremiumSource.PRICE_VS_NAV
    return None, None


def _build_row(cell: dict[str, Any]) -> ETFPremiumDiscountRecord:
    premium, premium_discount_source = _premium_discount(cell)
    raw_fund_id = str(cell.get("fund_id") or "").strip()
    fund_id = FundCode(raw_fund_id) if _FUND_ID_PATTERN.fullmatch(raw_fund_id) else None
    return ETFPremiumDiscountRecord(
        fund_id=fund_id,
        name=str(cell.get("fund_nm") or "") or None,
        index_name=str(cell.get("index_nm") or "") or None,
        price=_parse_number(cell.get("price")),
        pre_close=_parse_number(cell.get("pre_close")),
        change_ratio=parse_percent_ratio(_parse_number(cell.get("increase_rt"))),
        fund_nav=_parse_number(cell.get("fund_nav")),
        nav_date=parse_source_date(cell.get("nav_dt")),
        iopv=_parse_number(cell.get("iopv")),
        iopv_date=parse_source_date(cell.get("iopv_dt")),
        premium_discount=premium,
        premium_discount_source=premium_discount_source,
        apply_status=str(cell.get("apply_status") or ""),
        as_of=_as_of(cell),
    )


async def _request(kind: ETFKind) -> dict[str, Any]:
    stamp = int(time.time())
    if kind is ETFKind.ETF:
        url = f"{_JSL_HOST}/{_JSL_ETF_PATH}?___jsl=LST___t={stamp}&rp=25&page=1"
    else:
        url = f"{_JSL_HOST}/{_JSL_QDII_PATH}?___t={stamp}"
    headers = dict(_JSL_HEADERS)
    cookie = os.environ.get(_JSL_COOKIE_ENV, "").strip()
    if cookie:
        headers["Cookie"] = cookie
    body = await get_json(url, headers=headers)
    if not isinstance(body.get("rows"), list):
        raise SourcePayloadError("Jisilu returned an unexpected payload.")
    return body


async def _load(kind: ETFKind) -> dict[str, Any]:
    cached = _CACHE.get(kind)
    now = time.monotonic()
    if cached is not None and now - cached[0] < _JSL_CACHE_SECONDS:
        return cached[1]
    body = await _request(kind)
    _CACHE[kind] = (now, body)
    return body


async def fetch_premium_discount_list(kind: ETFKind = ETFKind.ETF) -> PremiumDiscountList:
    kind = ETFKind(kind)
    body = await _load(kind)
    rows = [_build_row(row["cell"]) for row in body["rows"] if "cell" in row]
    warn = str(body.get("warn") or "").strip() or None
    match = _TOTAL_PATTERN.search(warn) if warn is not None else None
    num_funds_total = parse_int(match.group(1)) if match else parse_int(body.get("total"))
    return PremiumDiscountList(funds=rows, warn=warn, num_funds_total=num_funds_total)
