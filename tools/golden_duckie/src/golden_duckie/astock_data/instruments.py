"""Explicit secid validation, lookup and fuzzy instrument search.

Every market instrument is addressed by an EastMoney secid
``<market>.<symbol>`` — for example ``1.600519`` (Shanghai stock),
``0.000001`` (Shenzhen stock), ``1.000300`` (CSI 300), ``2.930955`` (CSI
dividend low-vol), ``118.SHAU`` (SGE gold) or ``122.XAU`` (spot gold).

Bare 6-digit codes, ``sh``/``sz``/``bj`` prefixes and Chinese names are
deliberately rejected by the data layer: guessing the market from a numeric
prefix silently quotes the wrong instrument when an index and a stock share the
same digits (``000001`` is 平安银行; ``1.000001`` is 上证指数). ``search_instrument``
is the only fuzzy entry point, and it always returns a secid.

Known instruments are canonicalized case-insensitively against the snapshot /
metal / oil registries (``122.xau`` -> ``122.XAU``); unknown secids are
preserved as written. No market is inferred from a code prefix.
"""

import logging

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.instrument_catalog import (
    get_instrument_name,
    search_categories,
    search_entries,
    search_metals,
    search_oils,
)
from golden_duckie.astock_data.limits import MAX_NUM_SEARCH_HITS, check_limit
from golden_duckie.astock_data.models import InstrumentSearch, SearchHit, SearchKind
from golden_duckie.astock_data.sources import east_money
from golden_duckie.astock_data.sources.east_money import SEARCH_ALLOWED_CLASSES
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError
from golden_duckie.core.types import SecID

log = logging.getLogger(__name__)


def get_name(secid: SecID) -> str:
    """Human name of a secid, falling back to the secid itself."""
    return get_instrument_name(secid)


async def search_instruments(keyword: str, limit: int = 10) -> InstrumentSearch:
    """Translate a name/alias/pinyin into exact secids or enum keys."""
    keyword = keyword.strip()
    if not 1 <= len(keyword) <= 64:
        raise InvalidInputError("keyword must be 1-64 characters and must not be blank.")
    limit = check_limit(limit, MAX_NUM_SEARCH_HITS)

    hits = search_categories(keyword)
    hits.extend(search_metals(keyword, limit))
    try:
        items = await east_money.fetch_instrument_suggestions(keyword, min(limit * 4, 50))
    except GoldenDuckieError as exc:
        log.warning("EastMoney instrument suggestions unavailable for %r: %s", keyword, exc)
        items = []
    for hit in (
        *search_oils(keyword, limit),
        *search_entries(keyword, limit),
    ):
        if len(hits) >= limit:
            break
        if hit.secid is None or all(row.secid != hit.secid for row in hits):
            hits.append(hit)
    seen = {row.secid for row in hits if row.secid is not None}
    for item in items:
        if len(hits) >= limit:
            break
        if not isinstance(item, dict):
            continue
        raw_kind = item.get("Classify")
        if not isinstance(raw_kind, str):
            continue
        try:
            kind = SearchKind(raw_kind)
        except ValueError:
            continue
        if kind not in SEARCH_ALLOWED_CLASSES:
            continue
        raw_secid = item.get("QuoteID")
        if not isinstance(raw_secid, str) or not raw_secid.strip():
            continue
        try:
            secid = parse_secid(raw_secid)
        except InvalidInputError:
            continue
        if secid in seen:
            continue
        pinyin = item.get("PinYin")
        hits.append(
            SearchHit(
                name=str(item.get("Name") or ""),
                pinyin=str(pinyin) if pinyin is not None else None,
                market_label=str(item.get("SecurityTypeName") or ""),
                kind=kind,
                secid=secid,
            )
        )
        seen.add(secid)

    return InstrumentSearch(
        ok=True,
        keyword=keyword,
        num_hits=len(hits),
        hits=hits,
        has_more=len(hits) >= limit,
    )


__all__ = [
    "get_name",
    "search_instruments",
]
