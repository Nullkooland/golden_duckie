"""K-line parsing and multi-source orchestration.

Sources live in :mod:`golden_duckie.astock_data.sources`; this module orders
them, applies their ``supports`` guards, normalizes provider K-line rows and
converts payloads into typed rows. Local Parquet persistence lives in
:mod:`golden_duckie.astock_data.storage.kline`.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from functools import partial

import polars as pl

from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.instrument_catalog import get_instrument_name
from golden_duckie.astock_data.limits import (
    MAX_NUM_KLINE_BARS,
    MAX_NUM_SYNC_BARS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    DatasetStats,
    KlineBar,
    KlineSeries,
    KlineStorageSummary,
    KlineSyncReport,
    LocalData,
)
from golden_duckie.astock_data.sources import cni, csi, east_money, sge, sina, tencent, ths, yahoo
from golden_duckie.astock_data.sources.sge import SGE_INSTRUMENTS
from golden_duckie.astock_data.storage import kline as kline_storage
from golden_duckie.core.config import get_settings
from golden_duckie.core.errors import (
    DatasetNotFoundError,
    GoldenDuckieError,
    InvalidInputError,
    SourcePayloadError,
    StorageError,
)
from golden_duckie.core.http import fail_fast
from golden_duckie.core.parse import get_date_cn
from golden_duckie.core.types import DATE_PERIODS, Adjust, MarketType, Period, SecID

log = logging.getLogger(__name__)

STALE_FALLBACK_DAYS: int = 30
_PRIMARY_DAILY_SOURCES: frozenset[str] = frozenset(["ths", "east_money", "sge"])


_KlineFetcher = Callable[[SecID, Period, Adjust, int, str], Awaitable[KlinePayload]]


def _supports_everything(_secid: SecID, _period: Period, _adjust: Adjust) -> bool:
    return True


@dataclass(frozen=True, slots=True)
class _KlineSource:
    """One K-line adapter in the fallback chain."""

    name: str
    fetch: _KlineFetcher
    supports: Callable[[SecID, Period, Adjust], bool] = _supports_everything
    primary: bool = False
    """The source whose error is surfaced when the whole chain fails."""


def _sge_supports(secid: SecID, period: Period, _adjust: Adjust) -> bool:
    """SGE publishes official daily bars only, and only for its own contracts."""
    return secid in SGE_INSTRUMENTS and Period(period) is Period.DAILY


def _sina_supports(secid: SecID, period: Period, _adjust: Adjust) -> bool:
    market = secid.market
    if market not in (MarketType.SZ, MarketType.SH):
        return False
    if period not in DATE_PERIODS:
        return True
    code = secid.code
    # Sina caps daily history near 1023 bars; for individual A-share daily bars
    # let EastMoney/Tencent serve full history instead. Indices remain supported.
    return (market is MarketType.SH and code.startswith("000")) or (
        market is MarketType.SZ and code.startswith("399")
    )


def _resample_supports(_secid: SecID, period: Period, _adjust: Adjust) -> bool:
    """Only weekly/monthly bars are produced by local resampling of daily bars."""
    return Period(period) in (Period.WEEKLY, Period.MONTHLY)


def _resample_daily_bars(rows: list[KlineBar], period: Period) -> list[KlineBar]:
    """Aggregate daily bars into weekly (ISO week) or monthly bars."""
    grouped: dict[tuple[int, int], list[KlineBar]] = {}
    for row in rows:
        day = row.timestamp.date() if isinstance(row.timestamp, DateTime) else row.timestamp
        if period is Period.WEEKLY:
            iso = day.isocalendar()
            key = (iso.year, iso.week)
        else:
            key = (day.year, day.month)
        grouped.setdefault(key, []).append(row)
    out: list[KlineBar] = []
    previous_close: float | None = None
    for key in sorted(grouped):
        valid = sorted(
            (
                bar
                for bar in grouped[key]
                if bar.open is not None
                and bar.high is not None
                and bar.low is not None
                and bar.close is not None
            ),
            key=lambda bar: bar.timestamp,
        )
        if not valid:
            continue
        first = valid[0]
        last = valid[-1]
        assert first.open is not None and last.close is not None
        highs = [bar.high for bar in valid if bar.high is not None]
        lows = [bar.low for bar in valid if bar.low is not None]
        high = max(highs)
        low = min(lows)
        volumes = [bar.volume for bar in valid if bar.volume is not None]
        volume = int(sum(volumes)) if volumes else 0
        amounts = [bar.amount for bar in valid if bar.amount is not None]
        amount = sum(amounts) if amounts else None
        close = last.close
        has_prev = previous_close is not None and previous_close != 0
        change = round(close - previous_close, 4) if has_prev else None
        change_ratio = round(close / previous_close - 1, 6) if has_prev else None
        amplitude = round((high - low) / previous_close, 6) if has_prev else None
        out.append(
            KlineBar(
                timestamp=last.timestamp,
                open=first.open,
                high=high,
                low=low,
                close=close,
                volume=volume,
                amount=amount,
                amplitude=amplitude,
                change_ratio=change_ratio,
                change=change,
                turnover_rate=None,
            )
        )
        previous_close = close
    return out


async def _fetch_resampled(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:
    """Fallback: fetch daily bars and aggregate to weekly/monthly locally."""
    period = Period(period)
    factor = 5 if period is Period.WEEKLY else 22
    daily_limit = min(max(limit, 1) * factor + 40, 4000)
    data = await _fetch_bars(secid, Period.DAILY, adjust, daily_limit, label)
    resampled = _resample_daily_bars(list(data["bars"]), period)
    if limit > 0:
        resampled = resampled[-limit:]
    if not resampled:
        raise SourcePayloadError(f"no daily bars to resample for {label!r}.")
    return {
        "symbol_code": data.get("symbol_code", secid.code),
        "name": data.get("name"),
        "bars": resampled,
        "source": f"{data.get('source', 'unknown')}-resampled",
        "estimated_amount": data.get("estimated_amount", False),
    }


def _kline_sources() -> tuple[_KlineSource, ...]:
    # Built per call (not at import time) so tests and callers can patch the
    # module-level adapter names, and so the ordering is visible in one place.
    return (
        _KlineSource(sge.SOURCE_KEY, sge.fetch_kline, _sge_supports),
        _KlineSource(ths.SOURCE_KEY, ths.fetch_kline, ths.supports_kline, primary=True),
        _KlineSource(sina.SOURCE_KEY, sina.fetch_kline, _sina_supports),
        _KlineSource(east_money.SOURCE_KEY, east_money.fetch_kline, primary=True),
        _KlineSource(tencent.SOURCE_KEY, tencent.fetch_kline),
        _KlineSource(csi.SOURCE_KEY, csi.fetch_index_kline, csi.supports_kline),
        _KlineSource(cni.SOURCE_KEY, cni.fetch_index_kline, cni.supports_kline),
        _KlineSource(f"{sina.SOURCE_KEY}-futures", sina.fetch_futures_kline),
        # Yahoo blocks mainland-China IPs; keep it as the last-resort source.
        _KlineSource(yahoo.SOURCE_KEY, yahoo.fetch_kline),
        # Instruments whose sources only publish daily bars (SGE, Sina futures,
        # some HK/overseas series) still get weekly/monthly bars by resampling.
        _KlineSource("daily-resample", _fetch_resampled, _resample_supports),
    )


async def _fetch_bars(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    limit: int,
    label: str,
) -> KlinePayload:
    sources = [
        FallbackSource(
            source.name,
            partial(source.fetch, secid, period, adjust, limit, label),
            supports=partial(source.supports, secid, period, adjust),
            primary=source.primary,
        )
        for source in _kline_sources()
    ]
    return await run_fallback(
        sources,
        context=f"K-line {secid} ({label})",
        build_error=lambda detail: (
            f"no K-line source can serve {label!r} ({secid}): {detail}.{_kline_hint(secid, period)}"
        ),
    )


def _kline_hint(secid: SecID, period: Period) -> str:
    """Next step for the two families that have only one upstream."""
    market = secid.market
    if market is MarketType.CSI:
        return (
            " 2.* 中证指数的 K 线只有东财 push2his 一家；东财不可用时请等恢复，"
            "或改用等价的 1.510880 等 ETF 做基准，并在结论里注明 ETF 不含分红的口径差异。"
        )
    if market is MarketType.CNAL_SPOT:
        return (
            " 长江现货的长历史只有东财 push2his 一家；东财不可用时用 "
            "get_metal_price（自动回退世铝网）取当日价，或用 web_search 补当日行情。"
        )
    if market in {
        MarketType.NYMEX,
        MarketType.ICE,
        MarketType.SHFE,
        MarketType.DCE,
        MarketType.GLOBAL_SPOT,
        MarketType.HK_LONDON,
        MarketType.INE,
    }:
        return (
            " 期货/现货只有新浪期货逐日历史，且仅限日线：分钟线与周/月线仍然只有东财。"
            if Period(period) is not Period.DAILY
            else " 期货主连只有新浪 AL0/AU0 等逐日历史，东财不可达。"
        )
    return ""


def _rows_from_frame(frame: pl.DataFrame) -> list[KlineBar]:
    rows = (KlineBar.from_mapping(row) for row in frame.iter_rows(named=True))
    return [bar for bar in rows if bar is not None]


def _frame_name(frame: pl.DataFrame | None) -> str | None:
    if frame is None or frame.is_empty() or "name" not in frame.columns:
        return None
    value = frame["name"][0]
    return str(value) if value else None


async def _resolve_missing_name(
    secid: SecID,
    data: KlinePayload,
    existing_name: str | None,
) -> str | None:
    """Fill a missing K-line name from storage, the catalog or a THS quote."""
    raw_name = data.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        return raw_name
    if existing_name is not None and existing_name != "":
        return existing_name
    catalog_name = get_instrument_name(secid)
    if catalog_name != str(secid):
        return catalog_name
    if data.get("source") == ths.SOURCE_KEY:
        try:
            with fail_fast():
                snapshot = await ths.fetch_quote(secid)
        except GoldenDuckieError:
            return None
        if snapshot is not None and snapshot.name is not None and snapshot.name != "":
            return snapshot.name
    return None


def _stored_frame_is_fresh(frame: pl.DataFrame, period: Period) -> bool:
    if frame.is_empty():
        return False
    last_raw = frame["timestamp"].max()
    if isinstance(last_raw, DateTime):
        last_day = last_raw.date()
    elif isinstance(last_raw, Date):
        last_day = last_raw
    else:
        return False
    max_age = {
        Period.DAILY: 3,
        Period.WEEKLY: 10,
        Period.MONTHLY: 40,
    }.get(period, 1)
    return (get_date_cn() - last_day).days <= max_age


async def get_series(
    secid: SecID,
    period: Period = Period.DAILY,
    limit: int = 30,
    adjust: Adjust = Adjust.FORWARD,
) -> KlineSeries:
    """Return K-line data from storage when fresh and complete, else sources."""
    if secid.is_board:
        raise InvalidInputError(
            f"{secid} is a board secid; use get_board_stocks to list its constituents."
        )
    limit = check_limit(limit, MAX_NUM_KLINE_BARS)
    period = Period(period)
    adjust = Adjust(adjust)
    try:
        stored = await asyncio.to_thread(kline_storage.load_frame, secid, period, adjust)
    except DatasetNotFoundError, OSError:
        stored = None
    if stored is not None and stored.height >= limit and _stored_frame_is_fresh(stored, period):
        sliced = stored.tail(limit)
        rows = _rows_from_frame(sliced)
        return KlineSeries(
            ok=True,
            secid=secid,
            name=stored["name"][0] if stored.height else None,
            period=period,
            adjust=adjust,
            num_bars=len(rows),
            source="storage",
            estimated_amount=False,
            has_more=False,
            bars=rows,
        )

    data = await _fetch_bars(secid, period, adjust, limit, str(secid))
    rows = list(data["bars"])
    source = data.get("source", east_money.SOURCE_KEY)
    name = await _resolve_missing_name(secid, data, _frame_name(stored))
    _check_stale_fallback(secid, period, source, rows)
    try:
        await asyncio.to_thread(
            kline_storage.store_bars,
            secid,
            [asdict(row) for row in rows],
            period=period,
            adjust=adjust,
            name=name or "",
        )
    except (OSError, ValueError) as exc:
        log.warning("failed to update K-line storage for %s: %s", secid, exc)
    return KlineSeries(
        ok=True,
        secid=secid,
        name=name,
        period=period,
        adjust=adjust,
        num_bars=len(rows),
        source=source,
        estimated_amount=data.get("estimated_amount", False),
        has_more=len(rows) >= limit,
        bars=rows,
    )


def load_local_frame(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> pl.DataFrame:
    """Load a stored K-line frame through the public data facade."""
    return kline_storage.load_frame(
        secid,
        period,
        adjust,
        start_date=start_date,
        end_date=end_date,
    )


def load_series(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    limit: int | None = None,
    offset: int = 0,
) -> KlineSeries:
    """Load a paged local K-line series as the public KlineSeries model."""
    period = Period(period)
    adjust = Adjust(adjust)
    frame, metadata = kline_storage.load_page(
        secid,
        period,
        adjust,
        limit=limit,
        offset=offset,
    )
    rows = _rows_from_frame(frame)
    remaining_start = (
        max(0, metadata.num_rows_total - metadata.offset - limit) if limit is not None else 0
    )
    return KlineSeries(
        ok=True,
        secid=secid,
        name=frame["name"][0] if frame.height else None,
        period=period,
        adjust=adjust,
        num_bars=frame.height,
        source="storage",
        estimated_amount=False,
        has_more=remaining_start > 0,
        bars=rows,
        metadata=metadata,
    )


def _last_bar_day(rows: list[KlineBar]) -> Date:
    last = rows[-1].timestamp
    return last.date() if isinstance(last, DateTime) else last


def _check_stale_fallback(
    secid: SecID,
    period: Period,
    source: str,
    rows: list[KlineBar],
) -> None:
    if period is not Period.DAILY or source in _PRIMARY_DAILY_SOURCES:
        return
    last_day = _last_bar_day(rows)
    age = (get_date_cn() - last_day).days
    if age <= STALE_FALLBACK_DAYS:
        return
    raise SourcePayloadError(
        f"{source} returned a stale daily series for {secid}: last bar {last_day} "
        f"is {age} days old (limit {STALE_FALLBACK_DAYS}); refusing to write it to "
        "the local store. The fallback series may be a historical leftover; wait "
        "for EastMoney/SGE, or use a different source."
    )


def _sync_note(
    source: str,
    limit: int,
    num_bars_fetched: int,
    rows: list[KlineBar],
    info: KlineStorageSummary,
) -> str:
    if num_bars_fetched >= limit:
        return ""
    oldest = rows[0].timestamp.isoformat()[:10]
    first_day = info.first_timestamp.isoformat()[:10] if info.first_timestamp is not None else None
    if first_day is not None and first_day < oldest:
        return (
            f"{source} returned {num_bars_fetched} of {limit} requested bars; the stored "
            f"dataset already keeps older history from {info.first_timestamp}, so this "
            "update is incremental, not data loss."
        )
    if source == "sina" and num_bars_fetched >= 1023:
        return (
            f"{source} returned {num_bars_fetched} of {limit} requested bars (from {oldest}); "
            "Sina's K-line endpoint caps at about 1023 bars, so this is a source "
            f"limit, not necessarily the listing date. Stored history starts at "
            f"{info.first_timestamp}; re-run when EastMoney is reachable for older data."
        )
    if (
        first_day == oldest
        and info.num_rows == num_bars_fetched
        and info.num_rows_added == num_bars_fetched
    ):
        return (
            f"{source} returned {num_bars_fetched} of {limit} requested bars; the fetched "
            f"series starts at {oldest}, this source's earliest available bar. "
            "Check the instrument's listing/base date before treating it as "
            "missing history."
        )
    return (
        f"{source} returned {num_bars_fetched} of {limit} requested bars (from {oldest}); "
        f"the stored history starts at {info.first_timestamp}. Re-run the sync when "
        "EastMoney is reachable if you need more history."
    )


async def sync_dataset(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    limit: int = 1000,
) -> KlineSyncReport:
    """Explicit management update: fetch sources and store into local K-line storage."""
    limit = check_limit(limit, MAX_NUM_SYNC_BARS)
    period = Period(period)
    adjust = Adjust(adjust)
    data = await _fetch_bars(secid, period, adjust, limit, str(secid))
    rows = list(data["bars"])
    if not rows:
        raise SourcePayloadError(f"no K-line rows to store for {secid!r}.")
    source = data.get("source", east_money.SOURCE_KEY)
    existing: pl.DataFrame | None = None
    raw_name = data.get("name")
    if not (isinstance(raw_name, str) and raw_name.strip()):
        try:
            existing = await asyncio.to_thread(kline_storage.load_frame, secid, period, adjust)
        except DatasetNotFoundError, OSError:
            existing = None
    name = await _resolve_missing_name(secid, data, _frame_name(existing))
    _check_stale_fallback(secid, period, source, rows)
    try:
        info = await asyncio.to_thread(
            kline_storage.store_bars,
            secid,
            [asdict(row) for row in rows],
            period=period,
            adjust=adjust,
            name=name or "",
        )
    except (OSError, ValueError) as exc:
        raise StorageError(f"failed to write local K-line data: {exc}") from exc
    num_bars_fetched = len(rows)
    note = _sync_note(source, limit, num_bars_fetched, rows, info)
    return KlineSyncReport(
        ok=True,
        source=source,
        num_bars_requested=limit,
        num_bars_fetched=num_bars_fetched,
        estimated_amount=data.get("estimated_amount", False),
        secid=info.secid,
        name=info.name,
        period=info.period,
        adjust=info.adjust,
        path=info.path,
        num_rows=info.num_rows,
        num_rows_added=info.num_rows_added,
        first_timestamp=info.first_timestamp,
        last_timestamp=info.last_timestamp,
        note=note,
    )


async def list_local_data() -> LocalData:
    """List local K-line datasets through the public data facade."""
    datasets: list[DatasetStats] = await asyncio.to_thread(kline_storage.list_dataset_stats)
    return LocalData(
        ok=True,
        data_dir=get_settings().data_root(),
        num_datasets=len(datasets),
        datasets=datasets,
    )


__all__ = [
    "get_series",
    "list_local_data",
    "load_local_frame",
    "load_series",
    "sync_dataset",
]
