"""Spot-metal registry, search helpers and the two-source quote chain."""

import logging
from datetime import datetime as DateTime

from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.instrument_catalog import (
    METAL_SPOT,
    search_metals,
    select_registry_entries,
)
from golden_duckie.astock_data.models import (
    Instrument,
    MetalKey,
    MetalSpotQuote,
    MetalSpotQuotes,
    SearchHit,
)
from golden_duckie.astock_data.sources import cnal, east_money
from golden_duckie.astock_data.sources.east_money import (
    SPOT_METAL_SOURCE,
)
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.parse import CN_TZ, parse_rounded_float

log = logging.getLogger(__name__)

# 世铝网 table label -> registry key. Only 长江 A00 铝 is quoted on 有色宝长江
# under a different spelling than the EastMoney series.
_CNAL_LABELS: dict[MetalKey, tuple[str, ...]] = {
    MetalKey("copper"): ("1#铜",),
    MetalKey("aluminum"): ("a00铝", "a00铝锭"),
    MetalKey("zinc"): ("0#锌",),
    MetalKey("lead"): ("1#铅",),
    MetalKey("nickel"): ("1#镍",),
    MetalKey("tin"): ("1#锡",),
}


def search_spots(keyword: str, limit: int) -> list[SearchHit]:
    return search_metals(keyword, limit)


def _select_metal_keys(metal_keys: list[MetalKey] | None) -> list[Instrument]:
    return select_registry_entries(
        METAL_SPOT,
        metal_keys,
        MetalKey,
        error_message=lambda raw: (
            f"unknown metal {raw!r}; use copper/aluminum/zinc/lead/nickel/tin."
        ),
    )


async def _from_east_money(selected: list[Instrument]) -> MetalSpotQuotes:
    snapshots = await east_money.fetch_quotes([metal.secid for metal in selected])
    quotes = [
        MetalSpotQuote(
            metal=metal.label,
            symbol=metal.symbol or "",
            name=metal.name,
            secid=metal.secid,
            price=parse_rounded_float(snapshot.price, 2),
            change=parse_rounded_float(snapshot.change, 2),
            change_ratio=parse_rounded_float(snapshot.change_ratio, 4),
            prev_close=parse_rounded_float(snapshot.prev_close, 2),
        )
        for metal in selected
        if (snapshot := snapshots.get(metal.secid)) is not None
    ]
    if not quotes:
        raise SourcePayloadError("no base-metal spot quotes for the requested metals.")
    return MetalSpotQuotes(
        ok=True,
        source=SPOT_METAL_SOURCE,
        unit="元/吨",
        num_quotes=len(quotes),
        quotes=quotes,
    )


def _from_cnal_rows(
    selected: list[Instrument], rows: dict[str, cnal.CNALSpotQuote], push2_error: str | None = None
) -> MetalSpotQuotes:
    quotes: list[MetalSpotQuote] = []
    as_of: DateTime | None = None
    for metal in selected:
        key = MetalKey(metal.key)
        row = next((rows[label] for label in _CNAL_LABELS.get(key, ()) if label in rows), None)
        if row is None:
            continue
        prev_close = (
            row.price - row.change if row.change is not None and row.price is not None else None
        )
        change_ratio = (
            round(row.change / prev_close, 4)
            if row.change is not None and prev_close not in (None, 0)
            else None
        )
        quotes.append(
            MetalSpotQuote(
                metal=metal.label,
                symbol=metal.symbol or "",
                name=metal.name,
                secid=metal.secid,
                price=row.price,
                change=row.change,
                change_ratio=change_ratio,
                prev_close=parse_rounded_float(prev_close, 2),
                low=row.low,
                high=row.high,
            )
        )
        as_of = as_of or row.as_of
    if not quotes:
        missing = ", ".join(metal.label for metal in selected)
        raise SourcePayloadError(
            f"世铝网 returned no rows for the requested metals ({missing})"
            + (
                f"; east_money: {push2_error}"
                if push2_error is not None and push2_error != ""
                else ""
            )
            + "."
        )
    return MetalSpotQuotes(
        ok=True,
        source=cnal.SOURCE_NAME,
        unit="元/吨",
        num_quotes=len(quotes),
        quotes=quotes,
        as_of=as_of,
        note=(
            "东财 push2 未返回数据，改用世铝网（有色宝长江）的最近一期表："
            "price 为日均价、change 为当日涨跌、low/high 为报价区间；"
            "as_of 是该文章的发布时间，不保证是今天、也不是收盘时间。"
        ),
    )


async def get_spot_quotes(metal_keys: list[MetalKey] | None = None) -> MetalSpotQuotes:
    """长江有色 spot quotes: EastMoney push2 first, 世铝网 as the fallback.

    The fallback exists because the ``157.*spot*`` series has exactly one
    upstream. It reports ``source``/``as_of``/``note`` so callers can tell a
    live push2 number from a scraped daily table.
    """
    selected = _select_metal_keys(metal_keys)

    async def fetch_east_money() -> MetalSpotQuotes:
        return await _from_east_money(selected)

    async def fetch_cnal() -> MetalSpotQuotes:
        now = DateTime.now(CN_TZ)
        rows = await cnal.fetch_spot_quotes(month=now.month, day=now.day)
        return _from_cnal_rows(selected, rows)

    return await run_fallback(
        [
            FallbackSource("east_money", fetch_east_money, primary=True),
            FallbackSource("世铝网", fetch_cnal),
        ],
        context="base-metal spot quotes",
        build_error=lambda detail: f"no base-metal spot source answered: {detail}.",
    )
