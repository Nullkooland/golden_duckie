"""Provider module."""

from __future__ import annotations

from golden_duckie.astock_data.limits import (
    MAX_NUM_RANK_ROWS,
    MAX_NUM_SECTOR_FLOWS,
    MAX_NUM_STOCK_FLOW_DAYS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    BoardKind,
    FundFlow,
    FundFlowMarketSegment,
    FundFlowRecord,
    FundFlowScope,
    SectorFlowRecord,
    StockCode,
    StockFundFlow,
    StockFundFlowPoint,
)
from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.format import format_money
from golden_duckie.core.parse import (
    parse_float,
    parse_int,
    parse_percent_ratio,
    parse_rounded_float,
    parse_source_date,
    parse_str,
)
from golden_duckie.core.types import SecID

from . import transport
from .common import (
    _CLIST_SORT_FIELD_DEFAULT,
    _FFLOW_FIELDS1,
    _FFLOW_FIELDS2,
    _FFLOW_PATH,
    _FFLOW_UT,
    _FUND_FLOW_FS,
    _KLINE_HOST,
    _MAIN_FUND_FIELDS,
    _QUOTE_CLIST_PATH,
    _QUOTE_HOST,
    _SECTOR_FLOW_FIELDS,
    _SECTOR_FS,
)


async def fetch_main_fund_rank(
    limit: int = 20,
    market_segment: FundFlowMarketSegment = FundFlowMarketSegment.ALL,
) -> FundFlow:
    limit = check_limit(limit, MAX_NUM_RANK_ROWS)
    market_segment = FundFlowMarketSegment(market_segment)
    filter_expression = _FUND_FLOW_FS[market_segment]

    body = await transport._get_json(
        f"{_QUOTE_HOST}/{_QUOTE_CLIST_PATH}",
        {
            "pn": "1",
            "pz": str(limit),
            "po": "1",
            "np": "1",
            "fltt": "2",
            "invt": "2",
            "fid": _CLIST_SORT_FIELD_DEFAULT,
            "fs": filter_expression,
            "fields": _MAIN_FUND_FIELDS,
        },
    )
    data = body.get("data")
    ranking_rows = data.get("diff") if isinstance(data, dict) else None
    if not isinstance(ranking_rows, list):
        raise SourcePayloadError(
            f"no fund-flow ranking data for market segment {market_segment.value!r}."
        )

    rows: list[FundFlowRecord] = []
    for item in ranking_rows:
        if not isinstance(item, dict):
            continue
        main_net = parse_float(item.get("f62"))
        stock_code_text = parse_str(item.get("f12"))
        rows.append(
            FundFlowRecord(
                stock_code=(StockCode(stock_code_text) if stock_code_text is not None else None),
                name=parse_str(item.get("f14")),
                price=parse_rounded_float(item.get("f2")),
                change_ratio=parse_percent_ratio(item.get("f3")),
                main_net_inflow=main_net,
                main_net_inflow_text=format_money(main_net),
                main_net_ratio=parse_percent_ratio(item.get("f184")),
                super_large_net=parse_float(item.get("f66")),
                large_net=parse_float(item.get("f70")),
                medium_net=parse_float(item.get("f76")),
                small_net=parse_float(item.get("f78")),
            )
        )

    return FundFlow(
        ok=True,
        scope=FundFlowScope.MARKET,
        num_flows=len(rows),
        flows=rows,
        num_flows_total=parse_int(data.get("total")) if isinstance(data, dict) else None,
        has_more=len(rows) >= limit,
    )


async def _fetch_sector_fund_flow(
    kind: BoardKind = BoardKind.INDUSTRY,
    limit: int = 20,
) -> FundFlow:
    limit = check_limit(limit, MAX_NUM_SECTOR_FLOWS)
    kind = BoardKind(kind)
    filter_expression = _SECTOR_FS[kind]

    body = await transport._get_json(
        f"{_QUOTE_HOST}/{_QUOTE_CLIST_PATH}",
        {
            "pn": "1",
            "pz": str(limit),
            "po": "1",
            "np": "1",
            "fltt": "2",
            "invt": "2",
            "fid": _CLIST_SORT_FIELD_DEFAULT,
            "fs": filter_expression,
            "fields": _SECTOR_FLOW_FIELDS,
        },
    )
    data = body.get("data")
    ranking_rows = data.get("diff") if isinstance(data, dict) else None
    if not isinstance(ranking_rows, list):
        raise SourcePayloadError(f"no sector fund-flow data for kind {kind.value!r}.")

    rows: list[SectorFlowRecord] = []
    for item in ranking_rows:
        if not isinstance(item, dict):
            continue
        main_net = parse_float(item.get("f62"))
        rows.append(
            SectorFlowRecord(
                board_code=parse_str(item.get("f12")),
                name=parse_str(item.get("f14")),
                change_ratio=parse_percent_ratio(item.get("f3")),
                main_net_inflow=main_net,
                main_net_inflow_text=format_money(main_net),
                main_net_ratio=parse_percent_ratio(item.get("f184")),
                leading_stock=parse_str(item.get("f128")) or "-",
                leading_change_ratio=parse_percent_ratio(item.get("f136")),
            )
        )

    return FundFlow(
        ok=True,
        scope=FundFlowScope.SECTOR,
        num_flows=len(rows),
        flows=rows,
        num_flows_total=parse_int(data.get("total")) if isinstance(data, dict) else None,
        has_more=len(rows) >= limit,
    )


async def fetch_stock_fund_flow(secid: SecID, days: int = 30) -> StockFundFlow:
    secid.to_stock_code()
    days = check_limit(days, MAX_NUM_STOCK_FLOW_DAYS, "days")
    body = await transport._get_json(
        f"{_KLINE_HOST}/{_FFLOW_PATH}",
        {
            "lmt": str(days),
            "klt": "101",
            "secid": str(secid),
            "fields1": _FFLOW_FIELDS1,
            "fields2": _FFLOW_FIELDS2,
            "ut": _FFLOW_UT,
        },
    )
    data = body.get("data")
    if not isinstance(data, dict) or not data:
        raise SourcePayloadError(f"no fund-flow history for {secid!r}.")

    rows: list[StockFundFlowPoint] = []
    for line in data.get("klines") or []:
        parts = str(line).split(",")
        if len(parts) < 13:
            continue
        row_date = parse_source_date(parts[0])
        if row_date is None:
            continue
        main_net = parse_float(parts[1])
        rows.append(
            StockFundFlowPoint(
                date=row_date,
                close=parse_float(parts[11]),
                change_ratio=parse_percent_ratio(parts[12], 6),
                main_net_inflow=main_net,
                main_net_inflow_text=format_money(main_net),
                main_net_ratio=parse_percent_ratio(parts[6], 6),
                super_large_net=parse_float(parts[5]),
                super_large_net_ratio=parse_percent_ratio(parts[10], 6),
                large_net=parse_float(parts[4]),
                large_net_ratio=parse_percent_ratio(parts[9], 6),
                medium_net=parse_float(parts[3]),
                medium_net_ratio=parse_percent_ratio(parts[8], 6),
                small_net=parse_float(parts[2]),
                small_net_ratio=parse_percent_ratio(parts[7], 6),
            )
        )

    total = sum((row.main_net_inflow if row.main_net_inflow is not None else 0.0) for row in rows)
    return StockFundFlow(
        ok=True,
        secid=secid,
        name=parse_str(data.get("name")),
        num_points=len(rows),
        main_net_inflow_sum=total,
        main_net_inflow_sum_text=format_money(total),
        points=rows,
    )


async def fetch_market_fund_flow(
    scope: FundFlowScope = FundFlowScope.MARKET,
    kind: BoardKind = BoardKind.INDUSTRY,
    market_segment: FundFlowMarketSegment = FundFlowMarketSegment.ALL,
    limit: int = 20,
) -> FundFlow:
    """Unified market/sector capital-flow tool."""
    scope = FundFlowScope(scope)
    if scope is FundFlowScope.MARKET:
        return await fetch_main_fund_rank(limit, market_segment)
    return await _fetch_sector_fund_flow(kind, limit)
