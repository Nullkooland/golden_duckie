"""Market-wide aggregation: index, board, capital flows, limit-up pool and snapshot."""

import logging
import time
from datetime import date as Date

from golden_duckie.astock_data.contracts import QuotePayload
from golden_duckie.astock_data.instrument_catalog import (
    SNAPSHOT_CATEGORY_LABELS,
    SNAPSHOT_INSTRUMENTS,
    search_categories,
    search_entries,
)
from golden_duckie.astock_data.models import (
    BoardKind,
    BoardStocks,
    FallbackEvent,
    FundFlow,
    FundFlowMarketSegment,
    FundFlowScope,
    HostHealth,
    IndexConstituents,
    IndexPePoint,
    Instrument,
    LimitUpPool,
    MarketSnapshot,
    SnapshotCategory,
    SnapshotGroup,
    SnapshotQuote,
    SourceHealth,
    Turnover,
)
from golden_duckie.astock_data.sources import csi, east_money, sina, tencent, yahoo
from golden_duckie.astock_data.sources.east_money import (
    DATACENTER_SOURCE,
    PUSH2_STATUS,
    SNAPSHOT_SOURCE,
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
from golden_duckie.core.errors import (
    GoldenDuckieError,
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.format import format_money
from golden_duckie.core.http import fail_fast, http_state
from golden_duckie.core.parse import get_now_cn, parse_int
from golden_duckie.core.types import MarketType, SecID

log = logging.getLogger(__name__)


async def get_index_constituents(
    index_code: str = "000300", *, max_num_pages: int = 100
) -> IndexConstituents:
    """Latest recorded constituent list for one broad index code."""
    return await east_money.fetch_index_constituents(index_code, max_num_pages=max_num_pages)


async def get_index_pe_history(
    index_code: str,
    *,
    start_date: Date,
    end_date: Date | None = None,
) -> list[IndexPePoint]:
    """Official CSI rolling PE (TTM) history for one index code."""
    return await csi.fetch_index_pe_history(
        index_code,
        start_date=start_date,
        end_date=end_date,
    )


async def get_fund_flow(
    scope: FundFlowScope = FundFlowScope.MARKET,
    kind: BoardKind = BoardKind.INDUSTRY,
    market_segment: FundFlowMarketSegment = FundFlowMarketSegment.ALL,
    limit: int = 20,
) -> FundFlow:
    """Whole-market or sector capital-flow ranking."""
    return await east_money.fetch_market_fund_flow(scope, kind, market_segment, limit)


async def get_limit_up_pool(limit: int = 100) -> LimitUpPool:
    """Today's limit-up pool and streak ladder."""
    return await east_money.fetch_limit_up_pool(limit)


async def get_board_stocks(secid: SecID, limit: int = 50) -> BoardStocks:
    """Constituent stocks of one board secid, sorted by change ratio."""
    return await east_money.fetch_board_stocks(secid, limit)


async def get_source_health() -> SourceHealth:
    """Per-host failure counts, cooldown state and recent failover alerts."""
    state = http_state()
    now = time.monotonic()
    hosts = [
        HostHealth(
            host=row.host,
            num_failures=row.num_failures,
            cooling_down=row.cooling_down,
            retry_in_seconds=row.retry_in_seconds,
        )
        for row in state.throttle.snapshot()
    ]
    events = [
        FallbackEvent(
            at_seconds_ago=round(now - event.at, 1),
            context=event.context,
            source=event.source,
            error=event.error,
            error_type=event.error_type or "",
        )
        for event in state.fallback_events[-20:]
    ]
    return SourceHealth(
        ok=True,
        hosts=hosts,
        fallback_events=events,
        note=(
            "当前进程内各上游主机失败计数/冷却状态与最近 failover 告警；"
            "冷却中的主机在 retry_in_seconds 内会被直接跳过并回退到备用源。"
        ),
    )


def _select_snapshot_categories(
    categories: list[SnapshotCategory] | None,
) -> list[SnapshotCategory]:
    if categories is None or len(categories) == 0:
        return list(SNAPSHOT_CATEGORY_LABELS)
    chosen: list[SnapshotCategory] = []
    for raw in categories:
        try:
            category = SnapshotCategory(raw)
        except ValueError as exc:
            raise InvalidInputError(
                f"unknown snapshot category {raw!r}; "
                "use a_shares/hk/us/gold/metals/fx_bond/strategy."
            ) from exc
        if category not in chosen:
            chosen.append(category)
    return chosen


def _compute_snapshot_turnover(grouped: dict[str, SnapshotGroup]) -> Turnover | None:
    a_share_group = grouped.get(SnapshotCategory.A_SHARES.value)
    if a_share_group is None:
        return None
    a_shares = {quote.secid: quote for quote in a_share_group.quotes}
    sh_quote = a_shares.get(SecID(MarketType.SH, "000001"))
    sz_quote = a_shares.get(SecID(MarketType.SZ, "399001"))
    sh_amount = sh_quote.amount if sh_quote is not None else None
    sz_amount = sz_quote.amount if sz_quote is not None else None
    if sh_amount is None or sz_amount is None or sh_amount == 0 or sz_amount == 0:
        return None
    return Turnover(
        sh_amount=sh_amount,
        sz_amount=sz_amount,
        total_amount=sh_amount + sz_amount,
        total_text=format_money(sh_amount + sz_amount),
        unit="CNY",
        note="上证指数成交额 + 深证成指成交额（深市全市场口径）",
    )


def _snapshot_quote(entry: Instrument, snapshot: QuotePayload) -> SnapshotQuote:
    amount = parse_int(snapshot.amount)
    divisor = 100.0 if entry.unit == "%" else 1.0
    return SnapshotQuote(
        name=entry.name,
        secid=entry.secid,
        unit=entry.unit,
        price=snapshot.price / divisor if snapshot.price is not None else None,
        change=snapshot.change / divisor if snapshot.change is not None else None,
        change_ratio=snapshot.change_ratio,
        prev_close=snapshot.prev_close / divisor if snapshot.prev_close is not None else None,
        open=snapshot.open / divisor if snapshot.open is not None else None,
        high=snapshot.high / divisor if snapshot.high is not None else None,
        low=snapshot.low / divisor if snapshot.low is not None else None,
        volume_lots=snapshot.volume_lots,
        amount=amount,
        amount_text=format_money(amount),
        as_of=snapshot.as_of,
    )


def _group_snapshot(
    entries: list[Instrument],
    selected: list[SnapshotCategory],
    snapshots: dict[SecID, QuotePayload],
) -> dict[str, SnapshotGroup]:
    grouped: dict[str, SnapshotGroup] = {}
    for category in selected:
        items = [
            _snapshot_quote(entry, snapshot)
            for entry in entries
            if entry.category is category and (snapshot := snapshots.get(entry.secid)) is not None
        ]
        if items:
            grouped[category.value] = SnapshotGroup(
                label=SNAPSHOT_CATEGORY_LABELS[category], quotes=items
            )
    return grouped


async def _fetch_tencent_snapshot_groups(
    entries: list[Instrument], selected: list[SnapshotCategory]
) -> dict[str, SnapshotGroup]:
    secids = [entry.secid for entry in entries]
    snapshots = await tencent.fetch_quotes(secids)
    try:
        futures = await tencent.fetch_futures_quotes(secids)
    except GoldenDuckieError as exc:
        log.warning("Tencent futures snapshot unavailable (%s)", exc)
        futures = {}
    snapshots.update(futures)
    return _group_snapshot(entries, selected, snapshots)


async def get_snapshot(
    categories: list[SnapshotCategory] | None = None,
) -> MarketSnapshot:
    selected = _select_snapshot_categories(categories)
    entries = [entry for entry in SNAPSHOT_INSTRUMENTS if entry.category in selected]
    errors: list[str] = []
    try:
        with fail_fast():
            snapshots = await east_money.fetch_quotes([entry.secid for entry in entries])
        grouped = _group_snapshot(entries, selected, snapshots)
        num_quotes = sum(len(group.quotes) for group in grouped.values())
        if num_quotes == 0:
            raise SourcePayloadError("no market snapshot rows for the requested categories")
        present = {quote.secid for group in grouped.values() for quote in group.quotes}
        missing = [entry.name for entry in entries if entry.secid not in present]
        return MarketSnapshot(
            ok=True,
            source=SNAPSHOT_SOURCE,
            num_quotes=num_quotes,
            a_share_turnover=_compute_snapshot_turnover(grouped),
            groups=grouped,
            missing=missing,
        )
    except GoldenDuckieError as exc:
        errors.append(f"east_money: {exc}")
        log.warning("EastMoney snapshot unavailable (%s); trying Tencent", exc)

    grouped = {}
    try:
        with fail_fast():
            grouped = await _fetch_tencent_snapshot_groups(entries, selected)
    except GoldenDuckieError as exc:
        errors.append(f"tencent: {exc}")
        log.warning("Tencent snapshot unavailable (%s); trying Yahoo", exc)

    present = {quote.secid for group in grouped.values() for quote in group.quotes}
    us10y = next(
        (entry for entry in entries if entry.secid == SecID(MarketType.US_TREASURY, "US10Y")),
        None,
    )
    if us10y is not None and us10y.secid not in present:
        try:
            with fail_fast():
                yield_value = await east_money.fetch_us_treasury_yield_latest()
        except GoldenDuckieError as exc:
            errors.append(f"east_money_us10y: {exc}")
            log.warning("EastMoney US10Y unavailable (%s)", exc)
            yield_value = None
        if yield_value is not None:
            grouped.setdefault(
                SnapshotCategory.FX_BOND.value,
                SnapshotGroup(label=SNAPSHOT_CATEGORY_LABELS[SnapshotCategory.FX_BOND], quotes=[]),
            ).quotes.append(
                SnapshotQuote(
                    name=us10y.name,
                    secid=us10y.secid,
                    unit=us10y.unit,
                    price=yield_value,
                    change=None,
                    change_ratio=None,
                    prev_close=None,
                    open=None,
                    high=None,
                    low=None,
                    volume_lots=None,
                    amount=None,
                    amount_text="-",
                    as_of=get_now_cn(),
                )
            )
            present.add(us10y.secid)
    still_missing = [entry for entry in entries if entry.secid not in present]
    sina_used = 0
    futures_markets = {
        MarketType.SHFE,
        MarketType.DCE,
        MarketType.INE,
        MarketType.NYMEX,
        MarketType.ICE,
        MarketType.GLOBAL_SPOT,
    }
    for entry in still_missing:
        if entry.secid.market not in futures_markets:
            continue
        try:
            with fail_fast():
                snapshot = await sina.fetch_futures_quote(entry.secid)
        except GoldenDuckieError as exc:
            errors.append(f"sina: {exc}")
            log.warning("Sina futures snapshot unavailable (%s)", exc)
            break
        if snapshot is None or entry.category is None:
            continue
        group = grouped.setdefault(
            entry.category.value,
            SnapshotGroup(label=SNAPSHOT_CATEGORY_LABELS[entry.category], quotes=[]),
        )
        group.quotes.append(_snapshot_quote(entry, snapshot))
        present.add(entry.secid)
        sina_used += 1
    still_missing = [entry for entry in entries if entry.secid not in present]
    yahoo_used = 0
    if still_missing:
        try:
            with fail_fast():
                yahoo_quotes = await yahoo.fetch_quotes([entry.secid for entry in still_missing])
        except GoldenDuckieError as exc:
            errors.append(f"yahoo: {exc}")
            log.warning("Yahoo snapshot unavailable (%s)", exc)
        else:
            for entry in still_missing:
                snapshot = yahoo_quotes.get(entry.secid)
                if snapshot is None or entry.category is None:
                    continue
                group = grouped.setdefault(
                    entry.category.value,
                    SnapshotGroup(label=SNAPSHOT_CATEGORY_LABELS[entry.category], quotes=[]),
                )
                group.quotes.append(_snapshot_quote(entry, snapshot))
                present.add(entry.secid)
                yahoo_used += 1
    total = sum(len(group.quotes) for group in grouped.values())
    if total == 0:
        detail = "; ".join(errors) or "no source returned snapshot rows"
        raise SourcePayloadError(f"no market snapshot rows available: {detail}.")
    missing = [entry.name for entry in entries if entry.secid not in present]
    return MarketSnapshot(
        ok=True,
        source=(
            f"{TENCENT_NAME} + {DATACENTER_SOURCE}"
            + (f" + {SINA_NAME}" if sina_used else "")
            + (f" + {YAHOO_NAME}" if yahoo_used else "")
            + f" · {PUSH2_STATUS}"
        ),
        num_quotes=total,
        a_share_turnover=_compute_snapshot_turnover(grouped),
        groups=grouped,
        missing=missing,
        note=(
            f"{EAST_MONEY_SHORT_NAME} {PUSH2_STATUS}，指数回退{TENCENT_NAME}、"
            f"美债 10Y 回退{DATACENTER_SOURCE}"
            + (f"、期货/现货回退 {SINA_NAME}期货" if sina_used else "")
            + (f"、其余回退 {YAHOO_NAME}" if yahoo_used else "")
            + f"；{TENCENT_NAME}/该接口未覆盖的品种见 missing。"
        ),
    )


__all__ = [
    "SNAPSHOT_CATEGORY_LABELS",
    "SNAPSHOT_INSTRUMENTS",
    "get_board_stocks",
    "get_fund_flow",
    "get_index_constituents",
    "get_index_pe_history",
    "get_limit_up_pool",
    "get_snapshot",
    "get_source_health",
    "search_categories",
    "search_entries",
]
