"""Fetch market observations for document reconciliation (CLI helper).

Portfolio arithmetic stays offline; this module is only used by the CLI
``portfolio-check-market-observations`` command and the
``portfolio_check_market_observations`` MCP tool to build observations from astock_data.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import date as Date
from enum import StrEnum

from golden_duckie.astock_data.fund import get_nav_series
from golden_duckie.astock_data.instrument_catalog import SNAPSHOT_INSTRUMENTS
from golden_duckie.astock_data.kline import get_series
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.http import HttpState, open_http_state
from golden_duckie.core.types import Adjust, Period, SecID
from golden_duckie.portfolio.document import (
    PortfolioDocument,
    PortfolioDocumentQuote,
    normalize_label,
)
from golden_duckie.portfolio.models import MarketObservation, ObservationKind

log = logging.getLogger(__name__)

_MAX_CONCURRENT_FETCH = 4
_MAX_ERROR_CHARS = 160


# Reuse the astock_data market-snapshot registry instead of duplicating secids.
def _snapshot_aliases() -> list[tuple[str, SecID]]:
    pairs: list[tuple[str, SecID]] = []
    for entry in SNAPSHOT_INSTRUMENTS:
        names = (entry.name, str(entry.secid), entry.secid.code, *entry.aliases)
        for alias in names:
            key = normalize_label(alias)
            if key:
                pairs.append((key, entry.secid))
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


_SNAPSHOT_ALIAS_PAIRS = _snapshot_aliases()


def _resolve_snapshot_secid(label: str) -> SecID | None:
    """Resolve a document label to a secid using astock_data's snapshot registry."""
    norm = normalize_label(label)
    if not norm:
        return None
    for alias, secid in _SNAPSHOT_ALIAS_PAIRS:
        if alias == norm:
            return secid
    for alias, secid in _SNAPSHOT_ALIAS_PAIRS:
        if len(alias) >= 2 and alias in norm:
            return secid
    return None


class _FetchKind(StrEnum):
    KLINE = "kline"
    FUND = "fund"


@dataclass(frozen=True, slots=True)
class _FetchKey:
    """One upstream fetch, deduplicated across document quotes."""

    kind: _FetchKind
    target: SecID


@dataclass(frozen=True, slots=True)
class _FetchedValue:
    value: float
    change_ratio: float | None
    source: str


@dataclass(frozen=True, slots=True)
class _FetchOutcome:
    found: _FetchedValue | None = None
    error: str | None = None


def _resolve_quote_key(quote: PortfolioDocumentQuote) -> _FetchKey | None:
    """Map a parsed document row to the upstream series it can be checked against."""
    if quote.kind == ObservationKind.MARKET:
        secid = _resolve_snapshot_secid(quote.label)
        return _FetchKey(_FetchKind.KLINE, secid) if secid is not None else None
    if quote.kind == ObservationKind.STOCK and quote.secid:
        return _FetchKey(_FetchKind.KLINE, quote.secid)
    if quote.kind == ObservationKind.FUND and quote.secid:
        return _FetchKey(_FetchKind.FUND, quote.secid)
    return None


def _short_error(exc: Exception) -> str:
    text = " ".join(str(exc).split())
    if "no K-line source can serve" in text:
        return "无可用历史日线源（数据源暂不可用或仅有当日价）"
    return text.split(";")[0][:_MAX_ERROR_CHARS]


async def _fetch_kline_value(secid: SecID, as_of: Date) -> _FetchedValue | None:
    result = await get_series(
        secid,
        period=Period.DAILY,
        limit=90,
        adjust=Adjust.NONE,
    )
    rows = result.bars
    for row in rows:
        if row.timestamp == as_of and row.close is not None:
            return _FetchedValue(
                value=row.close,
                change_ratio=row.change_ratio,
                source=result.source,
            )
    return None


async def _fetch_fund_value(secid: SecID, as_of: Date) -> _FetchedValue | None:
    fund_nav_summary = await get_nav_series(secid, days=90)
    point = next(
        (item for item in fund_nav_summary.points if item.date == as_of.isoformat()),
        None,
    )
    if point is None:
        return None
    return _FetchedValue(
        value=point.nav,
        change_ratio=point.daily_return,
        source=fund_nav_summary.source,
    )


async def _fetch_key(key: _FetchKey, as_of: Date) -> _FetchOutcome:
    """Fetch one unique upstream series and isolate expected source failures."""
    try:
        if key.kind is _FetchKind.KLINE:
            found = await _fetch_kline_value(key.target, as_of)
        else:
            found = await _fetch_fund_value(key.target, as_of)
    except GoldenDuckieError as exc:
        message = _short_error(exc)
        log.warning(
            "market observation fetch failed for %s %s: %s",
            key.kind.value,
            key.target,
            exc,
        )
        return _FetchOutcome(error=message)
    return _FetchOutcome(found=found)


def _missing_detail(quote: PortfolioDocumentQuote, as_of: Date) -> str:
    if quote.kind == ObservationKind.FUND:
        return f"{as_of} 无基金净值"
    return f"{as_of} 无日线数据"


def _build_observation(
    quote: PortfolioDocumentQuote,
    key: _FetchKey,
    found: _FetchedValue,
    as_of: Date,
) -> MarketObservation:
    return MarketObservation(
        label=quote.label,
        value=found.value,
        change_ratio=found.change_ratio,
        as_of=as_of,
        source=found.source,
        kind=quote.kind,
        instrument_id=str(key.target),
    )


async def fetch_observations(
    markdown: str,
    as_of: Date,
    state: HttpState | None = None,
) -> tuple[list[MarketObservation], list[str]]:
    """Fetch daily-close/NAV observations for document market/stock/fund rows.

    Pass ``state`` to reuse an already-open HTTP state (MCP servers publish one
    for their whole lifespan); when omitted a fresh state is opened and closed.
    """
    observations: list[MarketObservation] = []
    unresolved: list[str] = []
    if state is not None:
        await _fetch_into(markdown, as_of, observations, unresolved)
    else:
        async with open_http_state():
            await _fetch_into(markdown, as_of, observations, unresolved)
    return observations, unresolved


async def _fetch_into(
    markdown: str,
    as_of: Date,
    observations: list[MarketObservation],
    unresolved: list[str],
) -> None:
    quotes = PortfolioDocument.parse(markdown).quotes()
    quote_keys = [(quote, _resolve_quote_key(quote)) for quote in quotes]
    unique_keys = list(dict.fromkeys(key for _, key in quote_keys if key is not None))
    semaphore = asyncio.Semaphore(_MAX_CONCURRENT_FETCH)

    async def _bounded(key: _FetchKey) -> _FetchOutcome:
        async with semaphore:
            return await _fetch_key(key, as_of)

    # Partial failures are expected: _fetch_key converts each to an outcome that
    # becomes a per-quote unresolved note below.
    try:
        async with asyncio.TaskGroup() as task_group:
            tasks = [task_group.create_task(_bounded(key)) for key in unique_keys]
    except* Exception as error_group:
        raise_first_exception(error_group)
    fetched = [task.result() for task in tasks]
    outcomes = dict(zip(unique_keys, fetched, strict=True))

    for quote, key in quote_keys:
        if key is None:
            unresolved.append(f"{quote.label}：无可用历史日线源")
            continue
        outcome = outcomes[key]
        if outcome.found is None:
            unresolved.append(f"{quote.label}：{outcome.error or _missing_detail(quote, as_of)}")
            continue
        observations.append(_build_observation(quote, key, outcome.found, as_of))
    if unresolved:
        log.warning(
            "market observations fetched=%d unresolved=%d",
            len(observations),
            len(unresolved),
        )
