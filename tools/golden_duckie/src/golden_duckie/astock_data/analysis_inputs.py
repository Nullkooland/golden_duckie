"""Analysis-ready data preparation and fetch orchestration.

This module owns all data acquisition inputs needed by the pure analysis layer:
it fetches, caches and shapes typed data, but performs no analytical decisions.
"""

import asyncio
import logging
from dataclasses import dataclass, replace
from datetime import date as Date
from datetime import datetime as DateTime
from datetime import timedelta as TimeDelta

import polars as pl

from golden_duckie.astock_data import stock_docs
from golden_duckie.astock_data.kline import load_series
from golden_duckie.astock_data.market import get_index_pe_history
from golden_duckie.astock_data.models import (
    BalanceDetail,
    CompanyType,
    DividendRecord,
    EquityStructure,
    FinancialReport,
    HKValuation,
    IndexPePoint,
    MarketQuote,
    StockEventKind,
    TreasuryYieldHistory,
)
from golden_duckie.astock_data.quote import get_hkd_cny_rate, get_quote
from golden_duckie.astock_data.sources.east_money import SOURCE_KEY as EAST_MONEY_SOURCE_KEY
from golden_duckie.astock_data.sources.east_money import fetch_hk_valuation
from golden_duckie.astock_data.stock.events import get_events
from golden_duckie.astock_data.stock.financials import (
    get_balance_detail,
    get_equity_structure,
    get_report,
)
from golden_duckie.astock_data.storage.stock import hk_valuation as hk_valuation_storage
from golden_duckie.astock_data.treasury import get_yield, get_yield_history
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.errors import DatasetNotFoundError, GoldenDuckieError, InvalidInputError
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.types import Adjust, MarketType, Period, SecID

log = logging.getLogger(__name__)

_DEFAULT_BENCHMARK_SECID = SecID(MarketType.SH, "000300")
_DEFAULT_HK_BENCHMARK_SECID = SecID(MarketType.GLOBAL_INDEX, "HSI")


@dataclass(frozen=True, slots=True)
class AHMarketData:
    a_quote: MarketQuote
    h_quote: MarketQuote
    fx_rate: float | None
    share_struct: EquityStructure | None
    h_valuation: HKValuation | None = None
    h_valuation_stale: bool = False


@dataclass(frozen=True, slots=True)
class QualityInputs:
    financial: FinancialReport
    balance: BalanceDetail
    dividends: list[DividendRecord]


@dataclass(frozen=True, slots=True)
class CyclicalInputs:
    financial: FinancialReport
    balance: BalanceDetail
    dividends: list[DividendRecord]
    quote: MarketQuote


@dataclass(frozen=True, slots=True)
class CapitalData:
    company_type: CompanyType | None
    financial: FinancialReport
    balance: BalanceDetail
    quote: MarketQuote
    treasury_y10: float | None
    hk_secid: SecID | None


@dataclass(frozen=True, slots=True)
class AHSnapshotInputs:
    secid: SecID
    hk_secid: SecID
    is_ah_tagged: bool
    data: AHMarketData


@dataclass(frozen=True, slots=True)
class MarketERPInputs:
    index_code: str
    start_date: Date | None
    end_date: Date
    pe_points: list[IndexPePoint]
    cn_history: TreasuryYieldHistory


async def load_local_kline_frame(
    secid: SecID,
    *,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    limit: int = 1500,
) -> tuple[str | None, pl.DataFrame]:
    """Load a local K-line series as a beta-ready date/close/amount frame."""
    result = await asyncio.to_thread(
        load_series,
        secid,
        period=period,
        adjust=adjust,
        limit=limit,
    )
    rows = [
        {
            "date": row.timestamp.date() if isinstance(row.timestamp, DateTime) else row.timestamp,
            "close": row.close,
            "amount": row.amount,
        }
        for row in result.bars
    ]
    schema = {"date": pl.Date, "close": pl.Float64, "amount": pl.Float64}
    frame = pl.DataFrame(rows, schema=schema) if rows else pl.DataFrame(schema=schema)
    return result.name, frame


def resolve_benchmark_secid(secid: SecID, benchmark_secid: SecID | None) -> SecID:
    if benchmark_secid is not None:
        return benchmark_secid
    if secid.market is MarketType.HK_STOCK:
        return _DEFAULT_HK_BENCHMARK_SECID
    return _DEFAULT_BENCHMARK_SECID


async def load_beta_frames(
    secid: SecID,
    benchmark_secid: SecID | None = None,
) -> tuple[SecID, str | None, pl.DataFrame, pl.DataFrame]:
    resolved = resolve_benchmark_secid(secid, benchmark_secid)
    try:
        async with asyncio.TaskGroup() as task_group:
            stock_task = task_group.create_task(load_local_kline_frame(secid))
            bench_task = task_group.create_task(load_local_kline_frame(resolved))
    except* Exception as error_group:
        raise_first_exception(error_group)
    stock_name, stock_frame = stock_task.result()
    _bench_name, bench_frame = bench_task.result()
    if stock_frame.is_empty() or bench_frame.is_empty():
        raise DatasetNotFoundError(
            "local daily K-line data missing; call astock_data.market_sync_kline first"
        )
    return resolved, stock_name, stock_frame, bench_frame


async def resolve_hkd_cny_rate() -> float | None:
    try:
        fx = await get_hkd_cny_rate()
        return fx.rate
    except GoldenDuckieError as primary_error:
        log.warning("HKD/CNY rate unavailable from primary sources: %s", primary_error)
    try:
        fx_quote = await get_quote(SecID(MarketType.FX_FIXING, "HKDCNYC"))
        return fx_quote.price
    except GoldenDuckieError as fallback_error:
        log.warning("HKD/CNY rate fallback unavailable: %s", fallback_error)
        return None


async def safe_hk_valuation(secid: SecID) -> tuple[HKValuation | None, bool]:
    """Return HK valuation plus whether it came from stale stored data."""
    from golden_duckie.astock_data.limits import SNAPSHOT_CACHE_TTL_SECONDS

    ttl = SNAPSHOT_CACHE_TTL_SECONDS
    entry, stored = await asyncio.gather(
        asyncio.to_thread(hk_valuation_storage.load_entry, secid),
        asyncio.to_thread(hk_valuation_storage.load_hk_valuation, secid),
    )
    if (
        stored is not None
        and entry is not None
        and (get_now_cn() - entry.updated_at).total_seconds() <= ttl
    ):
        return stored, False
    try:
        valuation = await fetch_hk_valuation(secid)
    except GoldenDuckieError as exc:
        if stored is not None:
            log.warning(
                "Hong Kong valuation unavailable for %s (%s); using stale stored valuation",
                secid,
                exc,
            )
            return stored, True
        log.warning("Hong Kong valuation unavailable for %s: %s", secid, exc)
        return None, False
    if ttl > 0:
        await asyncio.to_thread(
            hk_valuation_storage.store_hk_valuation,
            secid,
            valuation,
            source=EAST_MONEY_SOURCE_KEY,
        )
    return valuation, False


async def safe_equity_structure(secid: SecID) -> EquityStructure | None:
    try:
        return await get_equity_structure(secid)
    except GoldenDuckieError as exc:
        log.warning("equity structure unavailable for %s: %s", secid, exc)
        return None


async def fetch_quote_or_none(secid: SecID) -> MarketQuote | None:
    try:
        return await get_quote(secid)
    except GoldenDuckieError as exc:
        log.warning("optional quote unavailable for %s: %s", secid, exc)
        return None


async def load_ah_market_data(
    secid: SecID,
    hk_secid: SecID,
    *,
    a_quote: MarketQuote | None = None,
) -> AHMarketData:
    """Fetch the shared A/H quote, FX and share-structure inputs once."""
    try:
        async with asyncio.TaskGroup() as task_group:
            a_task = task_group.create_task(get_quote(secid)) if a_quote is None else None
            h_task = task_group.create_task(get_quote(hk_secid))
            fx_task = task_group.create_task(resolve_hkd_cny_rate())
            share_task = task_group.create_task(safe_equity_structure(secid))
            h_val_task = task_group.create_task(safe_hk_valuation(hk_secid))
    except* Exception as error_group:
        raise_first_exception(error_group)
    if a_quote is not None:
        resolved_a = a_quote
    else:
        assert a_task is not None
        resolved_a = a_task.result()
    fx_rate = fx_task.result()
    h_valuation, h_valuation_stale = h_val_task.result()
    return AHMarketData(
        a_quote=resolved_a,
        h_quote=h_task.result(),
        fx_rate=fx_rate,
        share_struct=share_task.result(),
        h_valuation=h_valuation,
        h_valuation_stale=h_valuation_stale,
    )


async def load_review_inputs(secid: SecID, periods: int = 8) -> FinancialReport:
    try:
        async with asyncio.TaskGroup() as task_group:
            company_task = task_group.create_task(
                asyncio.to_thread(stock_docs.get_company_type, secid)
            )
            financial_task = task_group.create_task(get_report(secid, periods))
    except* Exception as error_group:
        raise_first_exception(error_group)
    return replace(financial_task.result(), industry=company_task.result())


async def load_quality_inputs(secid: SecID) -> QualityInputs:
    try:
        async with asyncio.TaskGroup() as task_group:
            company_task = task_group.create_task(
                asyncio.to_thread(stock_docs.get_company_type, secid)
            )
            financial_task = task_group.create_task(get_report(secid, 40))
            balance_task = task_group.create_task(get_balance_detail(secid, 24))
            dividends_task = task_group.create_task(get_events(secid, StockEventKind.DIVIDEND, 50))
    except* Exception as error_group:
        raise_first_exception(error_group)
    financial = replace(financial_task.result(), industry=company_task.result())
    dividends = [row for row in dividends_task.result().events if isinstance(row, DividendRecord)]
    return QualityInputs(
        financial=financial,
        balance=balance_task.result(),
        dividends=dividends,
    )


async def load_cyclical_inputs(secid: SecID) -> CyclicalInputs:
    """Fetch financials, dividends and quote for normalized-earnings analysis."""
    try:
        async with asyncio.TaskGroup() as task_group:
            quality_task = task_group.create_task(load_quality_inputs(secid))
            quote_task = task_group.create_task(get_quote(secid))
    except* Exception as error_group:
        raise_first_exception(error_group)
    quality = quality_task.result()
    return CyclicalInputs(
        financial=quality.financial,
        balance=quality.balance,
        dividends=quality.dividends,
        quote=quote_task.result(),
    )


def _load_capital_doc_facts(secid: SecID) -> tuple[CompanyType | None, SecID | None]:
    company_type = stock_docs.get_company_type(secid)
    doc_path = stock_docs.find_doc(secid)
    doc_text = doc_path.read_text(encoding="utf-8") if doc_path else ""
    hk_secid = (
        stock_docs.parse_hk_secid(doc_text)
        if doc_text and stock_docs.check_ah_listing(doc_text)
        else None
    )
    return company_type, hk_secid


async def load_capital_data(
    secid: SecID,
    *,
    periods: int,
    risk_free: float | None,
) -> CapitalData:
    try:
        async with asyncio.TaskGroup() as task_group:
            doc_task = task_group.create_task(asyncio.to_thread(_load_capital_doc_facts, secid))
            financial_task = task_group.create_task(get_report(secid, periods))
            balance_task = task_group.create_task(get_balance_detail(secid, periods))
            quote_task = task_group.create_task(get_quote(secid))
            treasury_task = task_group.create_task(get_yield()) if risk_free is None else None
    except* Exception as error_group:
        raise_first_exception(error_group)
    company_type, hk_secid = doc_task.result()
    financial = replace(financial_task.result(), industry=company_type)
    treasury = treasury_task.result() if treasury_task is not None else None
    return CapitalData(
        company_type=company_type,
        financial=financial,
        balance=balance_task.result(),
        quote=quote_task.result(),
        treasury_y10=treasury.y10 if treasury is not None else None,
        hk_secid=hk_secid,
    )


async def load_ah_snapshot_inputs(secid: SecID) -> AHSnapshotInputs:
    doc_path = await asyncio.to_thread(stock_docs.find_doc, secid)
    if doc_path is None:
        raise DatasetNotFoundError(f"no stock research doc found for {secid}")
    text = await asyncio.to_thread(doc_path.read_text, encoding="utf-8")
    hk_secid = stock_docs.parse_hk_secid(text)
    is_ah_tagged = stock_docs.check_ah_listing(text)
    if hk_secid is None:
        raise InvalidInputError(
            f"{doc_path.name} has no valid hk_secid; add metadata.hk_secid for an A+H stock"
        )
    data = await load_ah_market_data(secid, hk_secid)
    return AHSnapshotInputs(secid=secid, hk_secid=hk_secid, is_ah_tagged=is_ah_tagged, data=data)


async def load_market_erp_inputs(
    index_code: str,
    start_date: Date | None,
    end_date: Date | None,
    *,
    now: Date,
) -> MarketERPInputs:
    end = end_date or now
    pe_start = start_date if start_date is not None else end - TimeDelta(days=90)
    try:
        async with asyncio.TaskGroup() as task_group:
            pe_task = task_group.create_task(
                get_index_pe_history(index_code, start_date=pe_start, end_date=end)
            )
            cn_task = task_group.create_task(
                get_yield_history(pe_start - TimeDelta(days=15), max_num_pages=50)
            )
    except* Exception as error_group:
        raise_first_exception(error_group)
    pe_points = pe_task.result()
    cn_history = cn_task.result()
    return MarketERPInputs(
        index_code=index_code,
        start_date=start_date,
        end_date=end,
        pe_points=pe_points,
        cn_history=cn_history,
    )


__all__ = [
    "AHMarketData",
    "AHSnapshotInputs",
    "CapitalData",
    "CyclicalInputs",
    "MarketERPInputs",
    "QualityInputs",
    "fetch_quote_or_none",
    "load_ah_market_data",
    "load_ah_snapshot_inputs",
    "load_beta_frames",
    "load_capital_data",
    "load_cyclical_inputs",
    "load_local_kline_frame",
    "load_market_erp_inputs",
    "load_quality_inputs",
    "load_review_inputs",
    "resolve_benchmark_secid",
    "resolve_hkd_cny_rate",
    "safe_equity_structure",
]
