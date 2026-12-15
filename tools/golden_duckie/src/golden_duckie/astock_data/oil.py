"""Crude-oil registry and source aggregation."""

import logging
from dataclasses import replace

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.astock_data.instrument_catalog import (
    OIL_SERIES,
    search_oils,
    select_registry_entries,
)
from golden_duckie.astock_data.models import (
    Instrument,
    OilKey,
    OilPoint,
    OilQuote,
    OilQuotes,
    SearchHit,
)
from golden_duckie.astock_data.sources import east_money, sina, tencent, yahoo
from golden_duckie.astock_data.sources.east_money import (
    OIL_SOURCE,
)
from golden_duckie.astock_data.sources.east_money import (
    SHORT_NAME as EAST_MONEY_SHORT_NAME,
)
from golden_duckie.astock_data.sources.sina import (
    SOURCE_NAME as SINA_NAME,
)
from golden_duckie.astock_data.sources.tencent import (
    SOURCE_NAME as TENCENT_NAME,
)
from golden_duckie.astock_data.sources.yahoo import (
    SOURCE_NAME as YAHOO_NAME,
)
from golden_duckie.core.errors import GoldenDuckieError, SourcePayloadError
from golden_duckie.core.http import fail_fast
from golden_duckie.core.parse import parse_rounded_float

log = logging.getLogger(__name__)


def search_quotes(keyword: str, limit: int) -> list[SearchHit]:
    """Fuzzy alias lookup used only by the resolve/search tool."""
    return search_oils(keyword, limit)


def _select_oil_keys(oil_keys: list[OilKey] | None) -> list[Instrument]:
    return select_registry_entries(
        OIL_SERIES,
        oil_keys,
        OilKey,
        error_message=lambda raw: f"unknown oil {raw!r}; use sc/brent/wti.",
    )


def _oil_quote(entry: Instrument, snapshot: QuotePayload) -> OilQuote:
    return OilQuote(
        oil=entry.label,
        symbol=entry.symbol or "",
        name=snapshot.name or entry.name,
        secid=entry.secid,
        exchange=entry.exchange or "",
        unit=entry.unit,
        price=parse_rounded_float(snapshot.price, 2),
        change=parse_rounded_float(snapshot.change, 2),
        change_ratio=parse_rounded_float(snapshot.change_ratio, 4),
        prev_close=parse_rounded_float(snapshot.prev_close, 2),
        open=parse_rounded_float(snapshot.open, 2),
        high=parse_rounded_float(snapshot.high, 2),
        low=parse_rounded_float(snapshot.low, 2),
    )


async def _attach_history(quotes: list[OilQuote], num_history_days: int) -> list[OilQuote]:
    """Attach the latest ``num_history_days`` daily close/settlement points.

    Reuses local daily K-line data read through the K-line facade; points carry
    the exchange settlement price when the upstream provides one.
    """
    from datetime import datetime as DateTime

    from golden_duckie.astock_data.kline import get_series
    from golden_duckie.core.types import Adjust, Period

    enriched: list[OilQuote] = []
    for quote in quotes:
        try:
            series = await get_series(
                quote.secid,
                Period.DAILY,
                limit=num_history_days,
                adjust=Adjust.NONE,
            )
        except GoldenDuckieError as exc:
            log.warning("oil history unavailable for %s: %s", quote.secid, exc)
            enriched.append(quote)
            continue
        points: list[OilPoint] = []
        for bar in series.bars:
            if bar.close is None:
                continue
            day = bar.timestamp.date() if isinstance(bar.timestamp, DateTime) else bar.timestamp
            settlement = bar.settlement if bar.settlement is not None else round(bar.close, 2)
            points.append(
                OilPoint(
                    date=day,
                    close=round(bar.close, 2),
                    settlement=round(settlement, 2),
                    settlement_is_close=bar.settlement is None,
                )
            )
        enriched.append(
            replace(quote, history=points[-num_history_days:] if num_history_days else points)
        )
    return enriched


async def get_quotes(
    oil_keys: list[OilKey] | None = None,
    num_history_days: int = 0,
) -> OilQuotes:
    selected = _select_oil_keys(oil_keys)
    errors: list[str] = []

    try:
        with fail_fast():
            snapshots = await east_money.fetch_quotes([oil.secid for oil in selected])
        quotes = [
            _oil_quote(oil, snapshot)
            for oil in selected
            if (snapshot := snapshots.get(oil.secid)) is not None
        ]
        if not quotes:
            raise SourcePayloadError("no crude oil quotes for the requested series")
        if num_history_days > 0:
            quotes = await _attach_history(quotes, num_history_days)
        return OilQuotes(
            ok=True,
            source=OIL_SOURCE,
            num_quotes=len(quotes),
            quotes=quotes,
            num_history_days=num_history_days or None,
        )
    except GoldenDuckieError as exc:
        errors.append(f"east_money: {exc}")
        log.warning("EastMoney oil quotes unavailable (%s); trying Tencent", exc)

    quotes = []
    try:
        with fail_fast():
            snapshots = await tencent.fetch_futures_quotes([oil.secid for oil in selected])
        quotes = [
            _oil_quote(oil, snapshot)
            for oil in selected
            if (snapshot := snapshots.get(oil.secid)) is not None
        ]
    except GoldenDuckieError as exc:
        errors.append(f"tencent: {exc}")
        log.warning("Tencent oil quotes unavailable (%s); trying Sina futures", exc)

    tencent_used = bool(quotes)
    returned = {quote.secid for quote in quotes}
    missing_entries = [oil for oil in selected if oil.secid not in returned]
    sina_used = 0
    if missing_entries:
        remaining: list[Instrument] = []
        for index, entry in enumerate(missing_entries):
            try:
                with fail_fast():
                    snapshot = await sina.fetch_futures_quote(entry.secid)
            except GoldenDuckieError as exc:
                errors.append(f"sina: {exc}")
                log.warning("Sina futures oil quotes unavailable (%s)", exc)
                remaining.extend(missing_entries[index:])
                break
            if snapshot is None:
                remaining.append(entry)
                continue
            quotes.append(_oil_quote(entry, snapshot))
            returned.add(entry.secid)
            sina_used += 1
        missing_entries = remaining
    yahoo_used = 0
    if missing_entries:
        try:
            with fail_fast():
                yahoo_quotes = await yahoo.fetch_quotes([oil.secid for oil in missing_entries])
        except GoldenDuckieError as exc:
            errors.append(f"yahoo: {exc}")
            log.warning("Yahoo oil quotes unavailable (%s)", exc)
        else:
            for oil in missing_entries:
                snapshot = yahoo_quotes.get(oil.secid)
                if snapshot is None:
                    continue
                quotes.append(_oil_quote(oil, snapshot))
                returned.add(oil.secid)
                yahoo_used += 1
    if not quotes:
        detail = "; ".join(errors) or "no source returned quotes"
        raise SourcePayloadError(f"no crude oil quotes available: {detail}.")
    missing = [oil.label for oil in selected if oil.secid not in returned]
    fallback_sources = [
        name
        for used, name in (
            (tencent_used, TENCENT_NAME),
            (sina_used > 0, SINA_NAME),
            (yahoo_used > 0, YAHOO_NAME),
        )
        if used
    ]
    if num_history_days > 0:
        quotes = await _attach_history(quotes, num_history_days)
    history_note = (
        f"history 为连续合约日线（最近 {num_history_days} 个交易日）；"
        "上游有官方结算价时返回结算价，无结算价时 settlement 以收盘价代替并标记 "
        "settlement_is_close；可直接用 history 复算 5 日涨跌幅。"
        if num_history_days > 0
        else None
    )
    notes = [
        note
        for note in (
            (
                f"{TENCENT_NAME}/{SINA_NAME}期货/{YAHOO_NAME} 不提供 "
                + "、".join(missing)
                + "，仅返回可得品种。"
                if missing
                else None
            ),
            history_note,
        )
        if note is not None and note != ""
    ]
    return OilQuotes(
        ok=True,
        source=" + ".join(fallback_sources) + f" · {EAST_MONEY_SHORT_NAME}不可用",
        num_quotes=len(quotes),
        quotes=quotes,
        note=" ".join(notes) if notes else "",
        num_history_days=num_history_days or None,
    )
