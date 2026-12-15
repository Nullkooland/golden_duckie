"""Market quote orchestration across the configured source adapters."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.models import FXRate, MarketQuote
from golden_duckie.astock_data.sources import east_money, sina, tencent, ths, yahoo
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_money
from golden_duckie.core.parse import parse_int
from golden_duckie.core.types import MarketType, SecID

log = logging.getLogger(__name__)

_QuoteFetcher = Callable[[SecID], Awaitable[QuotePayload | None]]


@dataclass(frozen=True, slots=True)
class _QuoteSource:
    """One quote adapter in the fallback chain."""

    name: str
    fetch: _QuoteFetcher
    primary: bool = False
    """The source whose error is surfaced when the whole chain fails."""


def _quote_sources() -> tuple[_QuoteSource, ...]:
    # Built per call so callers/tests can patch the module-level adapters.
    return (
        _QuoteSource(ths.SOURCE_KEY, ths.fetch_quote, primary=True),
        _QuoteSource(tencent.SOURCE_KEY, tencent.fetch_quote),
        _QuoteSource(east_money.SOURCE_KEY, east_money.fetch_quote, primary=True),
        _QuoteSource(sina.SOURCE_KEY, sina.fetch_quote),
        # Spot gold, crude oil and the futures main contracts are not A-share
        # symbols, so the ``sina`` adapter returns None for them; this one
        # covers ``nf_`` / ``hf_`` and is the only realtime source for those
        # instruments besides push2 and Yahoo.
        _QuoteSource(f"{sina.SOURCE_KEY}-futures", sina.fetch_futures_quote),
        # Yahoo blocks mainland-China IPs; keep it as the last-resort source.
        _QuoteSource(yahoo.SOURCE_KEY, yahoo.fetch_quote),
    )


async def _fetch_quote(secid: SecID) -> QuotePayload:
    sources = [
        FallbackSource(
            source.name,
            partial(source.fetch, secid),
            primary=source.primary,
        )
        for source in _quote_sources()
    ]
    return await run_fallback(
        sources,
        context=f"quote {secid}",
        build_error=lambda detail: f"no quote source returned a snapshot for {secid} ({detail}).",
    )


async def get_quote(secid: SecID) -> MarketQuote:
    if secid.is_board:
        raise InvalidInputError(
            f"{secid} is a board secid; use get_board_stocks to list its constituents."
        )
    snapshot = await _fetch_quote(secid)
    divisor = 100.0 if secid.market is MarketType.US_TREASURY else 1.0
    price = snapshot.price / divisor if snapshot.price is not None else None
    return MarketQuote(
        ok=True,
        as_of=snapshot.as_of,
        secid=secid,
        name=snapshot.name,
        price=price,
        change=snapshot.change / divisor if snapshot.change is not None else None,
        change_ratio=snapshot.change_ratio,
        open=snapshot.open / divisor if snapshot.open is not None else None,
        high=snapshot.high / divisor if snapshot.high is not None else None,
        low=snapshot.low / divisor if snapshot.low is not None else None,
        prev_close=snapshot.prev_close / divisor if snapshot.prev_close is not None else None,
        limit_up=snapshot.limit_up / divisor if snapshot.limit_up is not None else None,
        limit_down=snapshot.limit_down / divisor if snapshot.limit_down is not None else None,
        avg_price=snapshot.avg_price / divisor if snapshot.avg_price is not None else None,
        volume_lots=snapshot.volume_lots,
        amount=snapshot.amount,
        amount_text=format_money(snapshot.amount),
        turnover_rate=snapshot.turnover_rate,
        amplitude=snapshot.amplitude,
        volume_ratio=snapshot.volume_ratio,
        pe=snapshot.pe,
        pe_ttm=snapshot.pe_ttm,
        pb=snapshot.pb,
        total_market_cap=parse_int(snapshot.total_market_cap),
        total_market_cap_text=format_money(snapshot.total_market_cap),
        float_market_cap=parse_int(snapshot.float_market_cap),
        float_market_cap_text=format_money(snapshot.float_market_cap),
        halted=price is None or price == 0,
        source=snapshot.source,
        bid_levels=snapshot.bid_levels,
        ask_levels=snapshot.ask_levels,
    )


async def get_hkd_cny_rate() -> FXRate:
    """Latest HKD/CNY rate: EastMoney primary, Sina FX fallback."""
    return await run_fallback(
        [
            FallbackSource(
                east_money.SOURCE_KEY,
                east_money.fetch_hkd_cny_rate,
                primary=True,
            ),
            FallbackSource(sina.SOURCE_KEY, sina.fetch_hkd_cny_rate),
        ],
        context="HKD/CNY rate",
        build_error=lambda detail: f"HKD/CNY rate unavailable: {detail}.",
    )


__all__ = ["get_hkd_cny_rate", "get_quote"]
