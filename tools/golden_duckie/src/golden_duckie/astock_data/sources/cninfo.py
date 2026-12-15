"""CNINFO (巨潮资讯) announcement search adapter.

The public announcement search endpoint takes a form POST and requires the
stock's ``code,orgId`` pair. ``orgId`` is not derivable from the code for all
boards, so the official code -> orgId map is fetched once and cached; if it is
unreachable the legacy ``gs{prefix}0{code}`` rule is used.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import date as Date
from datetime import datetime as DateTime

from golden_duckie.astock_data.models import StockAnnouncementRecord, StockAnnouncements
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError, SourcePayloadError
from golden_duckie.core.http import get_bytes, get_json, post_form_json
from golden_duckie.core.parse import CN_TZ, parse_int, parse_str
from golden_duckie.core.types import MarketType, SecID

SOURCE_KEY: str = "cninfo"
SOURCE_NAME: str = "巨潮资讯"
_CNINFO_BASE_URL: str = "https://www.cninfo.com.cn"
_CNINFO_STATIC_BASE_URL: str = "https://static.cninfo.com.cn"
_QUERY_URL: str = f"{_CNINFO_BASE_URL}/new/hisAnnouncement/query"
_ORG_MAP_URL: str = f"{_CNINFO_BASE_URL}/new/data/szse_stock.json"
_DISCLOSURE_URL: str = f"{_CNINFO_BASE_URL}/new/disclosure/detail?annoId={{announcement_id}}"
_PDF_BASE_URL: str = f"{_CNINFO_STATIC_BASE_URL}/{{adjunct_url}}"
_HEADERS: dict[str, str] = {
    "Referer": f"{_CNINFO_BASE_URL}/new/disclosure",
    "Origin": _CNINFO_BASE_URL,
    "Accept": "application/json, text/javascript, */*; q=0.01",
}
_ORG_CACHE: dict[str, str] | None = None
_ORG_LOCK = asyncio.Lock()
log = logging.getLogger(__name__)


_TAG_PATTERN = re.compile(r"<[^>]+>")


def _clean_title(value: object) -> str | None:
    text = parse_str(value)
    if text is None:
        return None
    cleaned = html.unescape(_TAG_PATTERN.sub("", text)).strip()
    return cleaned or None


def _market_prefix(secid: SecID) -> str:
    if secid.market is MarketType.SH:
        return "sh"
    if secid.market is MarketType.SZ:
        code = secid.code
        if code.startswith(("4", "8", "92")):
            return "bj"
        return "sz"
    raise InvalidInputError(f"{secid} is not an A-share stock secid.")


def _legacy_org_id(secid: SecID) -> str:
    return f"gs{_market_prefix(secid)}0{secid.code}"


async def _load_org_map() -> dict[str, str] | None:
    try:
        body = await get_json(_ORG_MAP_URL, headers=_HEADERS)
    except GoldenDuckieError as exc:
        log.warning("CNINFO org map unavailable, using legacy orgId rule: %s", exc)
        return None
    stock_list = body.get("stockList")
    cache: dict[str, str] = {}
    if isinstance(stock_list, list):
        for item in stock_list:
            if not isinstance(item, dict):
                continue
            code = parse_str(item.get("code"))
            org_id = parse_str(item.get("orgId"))
            if code is not None and code != "" and org_id is not None and org_id != "":
                cache[code] = org_id
    return cache


def _cached_org_map() -> dict[str, str] | None:
    return _ORG_CACHE


async def resolve_org_id(secid: SecID) -> str:
    global _ORG_CACHE
    if _cached_org_map() is None:
        async with _ORG_LOCK:
            if _cached_org_map() is None:
                loaded = await _load_org_map()
                if loaded is not None:
                    _ORG_CACHE = loaded
    org_map = _cached_org_map()
    if org_map is not None:
        return org_map.get(secid.code) or _legacy_org_id(secid)
    return _legacy_org_id(secid)


async def fetch_announcements(
    secid: SecID,
    *,
    limit: int = 20,
    start_date: Date | None = None,
    end_date: Date | None = None,
    keyword: str | None = None,
    category: str | None = None,
) -> StockAnnouncements:
    """Recent CNINFO announcements for one stock, newest first."""
    if start_date is not None and end_date is not None and start_date > end_date:
        raise InvalidInputError("start_date must be on or before end_date.")
    org_id = await resolve_org_id(secid)
    if start_date is not None or end_date is not None:
        start = start_date.isoformat() if start_date is not None else ""
        end = end_date.isoformat() if end_date is not None else ""
        se_date = f"{start}~{end}"
    else:
        se_date = ""
    form = {
        "stock": f"{secid.code},{org_id}",
        "tabName": "fulltext",
        "pageSize": str(limit),
        "pageNum": "1",
        "column": "szse" if secid.market is MarketType.SZ else "sse",
        "category": category or "",
        "plate": "",
        "searchkey": keyword or "",
        "secid": "",
        "trade": "",
        "seDate": se_date,
        "sortName": "",
        "sortType": "",
        "isHLtitle": "true",
    }
    body = await post_form_json(_QUERY_URL, form, headers=_HEADERS)
    raw_rows = body.get("announcements")
    if not isinstance(raw_rows, list) or not raw_rows:
        return StockAnnouncements(
            ok=True,
            secid=secid,
            name=None,
            source=SOURCE_NAME,
            num_announcements_returned=0,
            num_announcements_total=parse_int(body.get("totalAnnouncement")),
            announcements=[],
            has_more=False,
            note="巨潮未返回公告；可能该股票在该区间没有公告或 orgId 未匹配。",
        )
    rows: list[StockAnnouncementRecord] = []
    for item in raw_rows[:limit]:
        if not isinstance(item, dict):
            continue
        announcement_id = parse_str(item.get("announcementId"))
        adjunct_url = parse_str(item.get("adjunctUrl"))
        raw_time = item.get("announcementTime")
        day: Date | None = None
        if isinstance(raw_time, (int, float)) and not isinstance(raw_time, bool):
            seconds = raw_time / 1000 if raw_time > 1e11 else raw_time
            day = DateTime.fromtimestamp(seconds, tz=CN_TZ).date()
        title = _clean_title(item.get("announcementTitle"))
        short_title = _clean_title(item.get("shortTitle"))
        rows.append(
            StockAnnouncementRecord(
                date=day,
                title=title,
                category=parse_str(item.get("announcementTypeName")),
                summary=short_title or title,
                url=_DISCLOSURE_URL.format(announcement_id=announcement_id)
                if announcement_id is not None and announcement_id != ""
                else None,
                pdf_url=_PDF_BASE_URL.format(adjunct_url=adjunct_url)
                if adjunct_url is not None and adjunct_url != ""
                else None,
                announcement_id=announcement_id,
            )
        )
    num_announcements_total = parse_int(body.get("totalAnnouncement"))
    first_row = raw_rows[0]
    return StockAnnouncements(
        ok=True,
        secid=secid,
        name=parse_str(first_row.get("secName")) if isinstance(first_row, dict) else None,
        source=SOURCE_NAME,
        num_announcements_returned=len(rows),
        num_announcements_total=num_announcements_total,
        announcements=rows,
        has_more=(num_announcements_total is not None and num_announcements_total > len(rows)),
        note=(
            "巨潮公告检索返回标题、分类、日期、详情链接与 PDF 链接；"
            "正文文本由 PDF 解析层从文档提取。"
        ),
    )


async def fetch_announcement_pdf(pdf_url: str) -> bytes:
    """Download one announcement PDF from the provider and validate its header."""
    if not pdf_url.startswith(("https://", "http://")):
        raise SourcePayloadError(f"unsupported announcement PDF URL: {pdf_url!r}")
    data = await get_bytes(pdf_url, headers=_HEADERS)
    if not data.startswith(b"%PDF"):
        raise SourcePayloadError("announcement document is not a PDF.")
    return data


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "fetch_announcement_pdf",
    "fetch_announcements",
    "resolve_org_id",
]
