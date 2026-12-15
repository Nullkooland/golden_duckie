"""长江有色 spot prices from 世铝网 (有色宝长江).

世铝网 publishes base-metal spot prices as a plain HTML table
("X月X日有色宝长江基本金属行情", 均价 + 涨跌), one article per trading day, linked
from a fixed listing page — no API key, no JS.

The page needs a browser ``User-Agent`` (our default headers already send one);
without it the site answers 404 for the very same URL.

Everything here is a parser plus one fetch; mapping labels to metal keys stays
in :mod:`golden_duckie.astock_data.metal`.
"""

import re
from dataclasses import dataclass
from datetime import datetime as DateTime

from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import CN_TZ, parse_float

_CNAL_HOST: str = "https://market.cnal.com"
_CNAL_LISTING_URL: str = f"{_CNAL_HOST}/changjiang/"
_CNAL_REFERER: str = f"{_CNAL_HOST}/"
SOURCE_KEY: str = "cnal"
SOURCE_NAME: str = "有色宝长江（世铝网）"
_ARTICLE_TITLE: str = "有色宝长江基本金属行情"

_LINK_RE = re.compile(r"""<a[^>]+href=["']([^"']+)["'][^>]*>([^<]*)</a>""")
_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_TIME_RE = re.compile(r"""<li[^>]*class=["']time["'][^>]*>([^<]+)<""", re.IGNORECASE)
_RANGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[-~～—–]|至)\s*(\d+(?:\.\d+)?)")


@dataclass(frozen=True, slots=True)
class CNALSpotQuote:
    """One metal row from a daily 世铝网 table."""

    label: str
    low: float | None
    high: float | None
    price: float | None
    change: float | None
    as_of: DateTime | None


def _parse_text(fragment: str) -> str:
    return _TAG_RE.sub("", fragment).replace("&nbsp;", " ").strip()


def _parse_number(text: str) -> str:
    """Strip the thousands separators and non-breaking spaces 日均价 may carry."""
    return text.replace(",", "").replace("\u00a0", "").replace(" ", "")


def _normalize_label(label: str) -> str:
    """``1# 铜`` / ``1#铜`` / ``A00 铝`` -> ``1#铜`` / ``a00铝``."""
    return re.sub(r"\s+", "", label).lower()


def _parse_listing(html: str) -> list[tuple[str, str]]:
    """(title, absolute url) of every daily 基本金属 article, newest first."""
    articles: list[tuple[str, str]] = []
    for href, raw_title in _LINK_RE.findall(html):
        title = _parse_text(raw_title)
        if _ARTICLE_TITLE not in title:
            continue
        url = href.strip()
        if url.startswith("//"):
            url = f"https:{url}"
        elif url.startswith("/"):
            url = f"{_CNAL_HOST}{url}"
        if not url.startswith("http"):
            continue
        articles.append((title, url))
    return articles


def _parse_published_at(html: str) -> DateTime | None:
    """Publish timestamp of an article as Beijing datetime."""
    match = _TIME_RE.search(html)
    if match is None:
        return None
    try:
        return (
            DateTime.strptime(match.group(1).strip(), "%Y-%m-%d %H:%M:%S")
            .replace(tzinfo=CN_TZ)
            .replace(tzinfo=None)
        )
    except ValueError:
        return None


def _parse_table(html: str) -> dict[str, CNALSpotQuote]:
    """Metal rows of one article, keyed by :func:`_normalize_label`."""
    as_of = _parse_published_at(html)
    rows: dict[str, CNALSpotQuote] = {}
    for row_html in _ROW_RE.findall(html):
        cells = [_parse_text(cell) for cell in _CELL_RE.findall(row_html)]
        if len(cells) < 4:
            continue
        label, range_text, price_text, change_text = cells[0], cells[1], cells[2], cells[3]
        price = parse_float(_parse_number(price_text))
        if price is None:
            continue
        range_match = _RANGE_RE.search(_parse_number(range_text))
        low = parse_float(range_match.group(1)) if range_match else None
        high = parse_float(range_match.group(2)) if range_match else None
        if low is not None and high is not None and low > high:
            low, high = high, low
        rows[_normalize_label(label)] = CNALSpotQuote(
            label=label,
            low=low,
            high=high,
            price=price,
            change=parse_float(_parse_number(change_text)),
            as_of=as_of,
        )
    if not rows:
        raise SourcePayloadError("世铝网 article had no usable 长江现货 rows.")
    return rows


async def fetch_spot_quotes(
    month: int | None = None, day: int | None = None
) -> dict[str, CNALSpotQuote]:
    """Newest daily 基本金属 table, preferring today's article when asked for."""
    listing = await get_text(_CNAL_LISTING_URL, referer=_CNAL_REFERER)
    articles = _parse_listing(listing)
    if not articles:
        raise SourcePayloadError("世铝网 listing page had no 长江现货 article links.")
    picked = articles[0]
    if month is not None and day is not None:
        prefix = f"{month}月{day}日"
        picked = next((item for item in articles if item[0].startswith(prefix)), picked)
    html = await get_text(picked[1], referer=_CNAL_REFERER)
    return _parse_table(html)


__all__ = [
    "SOURCE_KEY",
    "SOURCE_NAME",
    "CNALSpotQuote",
    "fetch_spot_quotes",
]
