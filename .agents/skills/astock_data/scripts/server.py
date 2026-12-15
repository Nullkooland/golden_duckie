"""astock_data MCP server (stdio transport).

The data plane lives in the ``golden_duckie`` package; this file is the whole
MCP surface: tool names, titles, annotations, schema constraints, the
error/result adapter and the transport bootstrap.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date as Date
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import AfterValidator, Field

from golden_duckie.astock_data import commodity, fund, hog, limits, market, oil
from golden_duckie.astock_data import metal as metal_data
from golden_duckie.astock_data.fund import ensure_fund_secid
from golden_duckie.astock_data.fund import get_nav_series as get_fund_nav_data
from golden_duckie.astock_data.instruments import search_instruments
from golden_duckie.astock_data.kline import get_series, list_local_data, load_series, sync_dataset
from golden_duckie.astock_data.market import get_snapshot
from golden_duckie.astock_data.models import (
    BalanceDetail,
    BoardKind,
    BoardStocks,
    CommodityKey,
    CommodityPrices,
    CompanyProfile,
    ConsensusForecast,
    ETFKind,
    ETFSort,
    FinancialIndicators,
    FinancialReport,
    FundFlow,
    FundFlowMarketSegment,
    FundFlowScope,
    FundNavSeries,
    HogPrice,
    HogProduct,
    IndexConstituents,
    InstrumentSearch,
    KlineShape,
    KlineSyncReport,
    LimitUpPool,
    LocalData,
    MarketQuote,
    MarketSnapshot,
    MetalKey,
    MetalSpotQuotes,
    OilKey,
    OilQuotes,
    ResearchReport,
    SegmentRevenue,
    SnapshotCategory,
    SourceHealth,
    StockAnnouncements,
    StockEventKind,
    StockEvents,
    StockFundFlow,
    TreasuryYield,
)
from golden_duckie.astock_data.presenters.kline import format_kline_series
from golden_duckie.astock_data.presenters.responses import (
    AnnouncementEvidenceView,
    ETFPremiumDiscountsView,
    KlineSeriesView,
    TreasuryYieldHistoryView,
)
from golden_duckie.astock_data.quote import get_quote
from golden_duckie.astock_data.stock.events import (
    get_announcements as get_stock_announcements_data,
)
from golden_duckie.astock_data.stock.events import get_events as get_stock_events_data
from golden_duckie.astock_data.stock.financials import (
    get_balance_detail as get_stock_balance_detail_data,
)
from golden_duckie.astock_data.stock.financials import get_company_profile
from golden_duckie.astock_data.stock.financials import (
    get_indicators as get_stock_financial_indicators_data,
)
from golden_duckie.astock_data.stock.financials import (
    get_report_with_company_type as get_stock_financial_report_data,
)
from golden_duckie.astock_data.stock.financials import (
    get_segment_revenue as get_stock_segment_revenue_data,
)
from golden_duckie.astock_data.stock.fund_flow import (
    get_flow as get_stock_fund_flow_data,
)
from golden_duckie.astock_data.stock.research_reports import (
    get_consensus_forecast,
    get_reports,
)
from golden_duckie.astock_data.treasury import get_yield as get_cn_treasury_yield_data
from golden_duckie.astock_data.treasury import (
    get_yield_history as get_cn_treasury_yield_history_data,
)
from golden_duckie.core.http import HttpState, open_http_state
from golden_duckie.core.types import Adjust, Period, SecID
from golden_duckie.interfaces.mcp import (
    LOCAL_READ_ONLY,
    READ_ONLY,
    WRITE_LOCAL,
    JsonInteger,
    McpToolAdapter,
    serve_stdio,
)
from golden_duckie.workflows import announcements as announcement_workflow

log = logging.getLogger("astock_data")

INSTRUCTIONS = (
    "A-share market data from EastMoney, Tencent, Sina, Tonghuashun, "
    "CSI/CNI official indices, ChinaBond and Yahoo Finance (no API key). "
    "Call market_search_instrument first to turn a Chinese name or pinyin into an exact "
    "secid or enum key; every other tool accepts only exact identifiers. "
    "Use market_get_quote for a snapshot, market_get_kline for OHLCV history, "
    "which automatically reuses fresh local storage or fetches and stores new bars; "
    "market_sync_kline/market_load_kline/market_list_local_data are storage "
    "management tools and should only be used when the user explicitly asks to "
    "inspect or modify stored history; "
    "market_get_metal_price / market_get_oil_price / market_get_commodity_price / "
    "market_get_snapshot for base-metal spot, "
    "crude-oil and the weekly market snapshot, market_get_fund_flow for market/sector "
    "capital flow, stock_get_fund_flow for one stock's daily flow, "
    "stock_get_financial_report for full F10 income/balance/cashflow statements, "
    "stock_get_balance_detail for detailed balance-sheet inputs, "
    "stock_get_financial_indicators for EastMoney ROIC/tax-rate/share/R&D indicators, "
    "financial statement/balance/indicator tools automatically use the local "
    "TTL snapshot cache and live fallback inside the data layer, "
    "stock_get_profile for company/industry classification (EM2016/CSRC), "
    "stock_get_consensus_forecast for Tonghuashun F10 institutional consensus "
    "EPS/net-profit forecasts by fiscal year, "
    "market_get_index_constituents for broad-index constituent lists, "
    "market_get_treasury_yield for the CNY risk-free anchor, "
    "market_get_treasury_yield_history for historical CN 10Y yields, stock_get_events "
    "for holder count / dividend / unlock histories and "
    "stock_get_research_report for 个股研报. List tools cap rows with limit and report "
    "has_more / num_*_total; when has_more is true, raise max_num_* or page with "
    "offset instead of assuming the list is complete. Do not compute indicators or arithmetic "
    "by hand: use the astock_analysis and portfolio_analysis servers. Prices "
    "are CNY; USD instruments (spot gold, Brent, WTI) carry their own unit. "
    "118.SHAU daily bars come from the Shanghai Gold Exchange official close "
    '(source="sge"), which is the valuation price for 积存金.'
)

SECID = Annotated[
    SecID,
    Field(
        description=(
            "Explicit EastMoney secid: <market>.<symbol>, e.g. 1.600519, "
            "0.000001, 1.000300, 122.XAU (spot gold), 118.SHAU (SGE gold), "
            "142.scm (上海原油). Resolve names/bare codes with market_search_instrument."
        ),
    ),
]
PERIOD = Annotated[
    Period,
    Field(description="Bar period: daily, weekly, monthly, or 5min/15min/30min/60min."),
]
ADJUST = Annotated[
    Adjust,
    Field(description="Price adjustment: forward (前复权, default), backward, or none."),
]


@asynccontextmanager
async def _lifespan(_app: MCPServer) -> AsyncGenerator[HttpState]:
    """Give the server pooled HTTP clients for its whole lifetime."""
    async with hog.open_session(), open_http_state() as state:
        yield state


server = MCPServer(
    name="astock_data",
    title="A-share market data",
    version="1.0.0",
    instructions=INSTRUCTIONS,
    lifespan=_lifespan,
)


# ---- MCP adapter -----------------------------------------------------------


_adapter = McpToolAdapter(server, log)
tool = _adapter.tool


# ---- tools -----------------------------------------------------------------


@tool(
    title="Quote snapshot",
    description=(
        "Real-time quote for a stock, index, ETF/OTC fund, spot gold, crude-oil "
        "future, FX mid-price or US treasury yield. Falls back EastMoney → "
        "Tencent → Sina → Sina futures (nf_/hf_, the only realtime source for "
        "113.alm / 113.aum / 122.XAU / 142.scm) → Yahoo Finance and reports "
        "which source answered."
    ),
    annotations=READ_ONLY,
)
async def market_get_quote(secid: SECID) -> MarketQuote:
    return await get_quote(secid)


@tool(
    title="Base-metal spot prices",
    description=(
        "长江有色 spot prices for copper, aluminum, zinc, lead, nickel and tin "
        "in CNY per tonne. Omit metal_keys for all six. Spot series have no volume, "
        "so volume-based indicators do not apply. Falls back from EastMoney push2 "
        'to 世铝网（有色宝长江）: source="cnal" then carries as_of (publish '
        "time, not the close), low/high (报价区间) and a note."
    ),
    annotations=READ_ONLY,
)
async def market_get_metal_price(
    metal_keys: Annotated[
        list[MetalKey] | None,
        Field(description="Exact enum keys; omit for all six metals."),
    ] = None,
) -> MetalSpotQuotes:
    return await metal_data.get_spot_quotes(metal_keys)


@tool(
    title="Crude-oil futures",
    description=(
        "Crude oil quotes: 上海原油 (INE, 元/桶), Brent and WTI "
        "(USD/barrel). Omit oil_keys for all three. Do not compare CNY and USD "
        "price levels directly. Falls back EastMoney → Tencent → Yahoo Finance."
    ),
    annotations=READ_ONLY,
)
async def market_get_oil_price(
    oil_keys: Annotated[
        list[OilKey] | None,
        Field(description="Exact enum keys sc/brent/wti; omit for all three."),
    ] = None,
    history_days: Annotated[
        JsonInteger,
        Field(
            ge=0,
            le=120,
            description=(
                "When >0, attach the latest N daily close/settlement points per oil "
                "(Sina continuous futures; use for 5-day change and threshold checks)."
            ),
        ),
    ] = 0,
) -> OilQuotes:
    return await oil.get_quotes(oil_keys, num_history_days=history_days)


@tool(
    title="Spot commodity benchmark prices",
    description=(
        "生意社 (100ppi) spot commodity benchmark daily series: 硫磺、尿素、磷酸一铵、"
        "磷酸氢二铵、动力煤、炼焦煤、生猪、玉米、豆粕、铜、铝、锌、苯乙烯、乙二醇、"
        "丙烯、甲醇、黄磷、磷酸、LDPE/HDPE/LLDPE、PP(拉丝/纤维)、锗. Omit "
        "commodity_keys for every series. Each quote carries latest price, unit, "
        "1/5/20-day changes, window low/high and daily history. The upstream chart "
        "returns about three months (~92 calendar days), not 120 days; 磷矿石、"
        "复合肥、氧化铝 are not covered by this source."
    ),
    annotations=READ_ONLY,
)
async def market_get_commodity_price(
    commodity_keys: Annotated[
        list[CommodityKey] | None,
        Field(description="Exact enum keys; omit for every covered commodity."),
    ] = None,
    days: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_COMMODITY_DAYS,
            description="Number of latest daily points to return.",
        ),
    ] = 90,
) -> CommodityPrices:
    return await commodity.get_prices(commodity_keys, days=days)


@tool(
    title="Data source health / failover alerts",
    description=(
        "Inspect the current HTTP source state: per-host failure counts, "
        "cooldown status with remaining seconds, and recent failover alerts "
        "recorded when a primary source failed and a fallback was tried. Use "
        "this to explain degraded fields instead of guessing."
    ),
    annotations=READ_ONLY,
)
async def market_get_source_health() -> SourceHealth:
    return await market.get_source_health()


@tool(
    title="Market snapshot",
    description=(
        "One-call market snapshot for the weekly review: A-share and HK indices, US "
        "reference indices, gold, aluminum/copper, 美元指数, 人民币中间价, "
        "美国10年期国债收益率, 红利低波100, 生猪主连 and 布伦特原油. Every quote carries its "
        "own unit; a_share_turnover adds 上证 + 深证 turnover. When EastMoney "
        "push2 is down it falls back to Tencent, the EastMoney datacenter and "
        "Yahoo Finance, and lists what no source covered in missing."
    ),
    annotations=READ_ONLY,
)
async def market_get_snapshot(
    categories: Annotated[
        list[SnapshotCategory] | None,
        Field(
            description=(
                "Exact category keys a_shares/hk/us/gold/metals/fx_bond/strategy; "
                "omit for every snapshot category."
            )
        ),
    ] = None,
) -> MarketSnapshot:
    return await get_snapshot(categories)


@tool(
    title="OTC fund NAV history",
    description=(
        "Unit-NAV history for an OTC open-end fund (天天基金): latest NAV, daily "
        "change, cumulative NAV, window high/low and the last N points. OTC "
        "funds have no intraday price and no volume."
    ),
    annotations=READ_ONLY,
)
async def market_get_fund_nav(
    secid: Annotated[
        SecID,
        AfterValidator(ensure_fund_secid),
        Field(
            description=(
                "OTC fund secid, e.g. 150.000961 "
                "(resolve bare codes with market_search_instrument)."
            ),
        ),
    ],
    days: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_FUND_NAV_DAYS,
            description="Number of NAV points to return.",
        ),
    ] = 30,
) -> FundNavSeries:
    return await get_fund_nav_data(secid, days)


@tool(
    title="ETF premium / discount",
    description=(
        "ETF / QDII premium-discount table from 集思录, with a markdown table. "
        "Guests see the first 20 rows only; set JSL_COOKIE for the full list."
    ),
    annotations=READ_ONLY,
)
async def market_get_etf_premium_discount(
    kind: Annotated[ETFKind, Field(description="etf or qdii.")] = ETFKind.ETF,
    secid: Annotated[
        SecID,
        Field(
            description=(
                "Optional fund/ETF secid, e.g. 1.510300 or 150.000961; JSL "
                "filters on its own 6-digit fund_id."
            ),
        ),
    ]
    | None = None,
    sort: Annotated[
        ETFSort,
        Field(description="premium_desc, discount_desc or fund_id."),
    ] = ETFSort.PREMIUM_DESC,
    limit: Annotated[
        JsonInteger,
        Field(ge=1, le=limits.MAX_NUM_ETFS, description="Rows to return."),
    ] = 20,
) -> ETFPremiumDiscountsView:
    return await fund.get_etf_premium_discounts(kind, secid, sort, limit)


@tool(
    title="Live-hog spot price",
    description=(
        "Daily hog-chain prices: 全国出栏均价 (元/kg — this IS its 瘦肉型肉猪 "
        "series), 三元仔猪 and 后备二元母猪 (元/头), 普通猪肉 retail (元/kg), the "
        "feed side 玉米 / 豆粕 (元/kg, 搜猪网不足 60 点时回退生意社基准价并换算), "
        "and lean_futures 生猪主连（大商所，元/吨，新浪期货日线）, with 1/5/20-day "
        "changes. 生猪主连 is a futures series; pork wholesale is not covered."
    ),
    annotations=READ_ONLY,
)
async def market_get_hog_price(
    product: Annotated[
        HogProduct,
        Field(
            description=(
                "national (出栏均价/瘦肉型), piglet (三元仔猪), sow (后备二元母猪), "
                "pork (普通猪肉零售), corn (玉米), soymeal (豆粕) or "
                "lean_futures (生猪主连，元/吨)."
            )
        ),
    ] = HogProduct.NATIONAL,
    days: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_HOG_DAYS,
            description="Number of daily points to return.",
        ),
    ] = 90,
) -> HogPrice:
    return await hog.get_price(product, days)


@tool(
    title="Resolve an instrument to a secid",
    description=(
        "The only tool that accepts a name, alias or pinyin. Maps stocks, "
        "indices, funds, boards, spot gold, metals, crude oil and snapshot items "
        "to an exact secid or enum key. Call it before any other tool."
    ),
    annotations=READ_ONLY,
)
async def market_search_instrument(
    keyword: Annotated[
        str,
        Field(
            description="Chinese name, alias, pinyin or partial secid.",
            min_length=1,
            max_length=64,
        ),
    ],
    limit: Annotated[
        JsonInteger,
        Field(ge=1, le=limits.MAX_NUM_SEARCH_HITS, description="Maximum hits."),
    ] = 10,
) -> InstrumentSearch:
    return await search_instruments(keyword, limit)


@tool(
    title="Market and sector capital flow",
    description=(
        "Market-wide or sector capital-flow ranking for the trading day. "
        "scope=market: stocks ranked by main-capital net inflow with the "
        "super-large / large / medium / small order breakdown; filter by "
        "market (all, sh, sz, cyb, kcb, bj — these are market universes, not "
        "index secids). scope=sector: industry or concept sector ranking with "
        "the leading stock and its change %. num_flows_total/has_more report "
        "truncation. For one stock's daily flow use stock_get_fund_flow."
    ),
    annotations=READ_ONLY,
)
async def market_get_fund_flow(
    scope: Annotated[FundFlowScope, Field(description="market or sector.")] = FundFlowScope.MARKET,
    market_segment: Annotated[
        FundFlowMarketSegment,
        Field(description="market scope only: all, sh, sz, cyb, kcb or bj."),
    ] = FundFlowMarketSegment.ALL,
    kind: Annotated[
        BoardKind, Field(description="sector scope only: industry or concept.")
    ] = BoardKind.INDUSTRY,
    limit: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_RANK_ROWS,
            description="Rows to return (market max 100, sector max 50).",
        ),
    ] = 20,
) -> FundFlow:
    return await market.get_fund_flow(scope, kind, market_segment, limit)


@tool(
    title="Stock capital-flow history",
    description=(
        "Daily capital flow for one stock, oldest first: close, change % and "
        "main / super-large / large / medium / small order net inflow plus each "
        "share of turnover, and the window total of main net inflow in "
        "main_net_sum."
    ),
    annotations=READ_ONLY,
)
async def stock_get_fund_flow(
    secid: SECID,
    days: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_STOCK_FLOW_DAYS,
            description="Most recent trading days.",
        ),
    ] = 30,
) -> StockFundFlow:
    return await get_stock_fund_flow_data(secid, days)


@tool(
    title="K-line history",
    description=(
        "Historical OHLCV rows for a stock, fund, index, spot gold or crude-oil "
        "future. The aggregation layer reuses fresh, complete local storage or "
        "fetches upstream (SGE → Sina → EastMoney → Tencent → Sina futures → "
        "Yahoo; adjusted stock bars start at EastMoney because Sina daily data is "
        "unadjusted) and updates storage automatically. Use shape=rows for typed "
        "records or shape=columns for column arrays ready for pl.DataFrame("
        "output columns); has_more=true means the limit cut the history short."
    ),
    annotations=WRITE_LOCAL,
)
async def market_get_kline(
    secid: SECID,
    period: PERIOD = Period.DAILY,
    limit: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_KLINE_BARS,
            description="Most recent bars to return.",
        ),
    ] = 30,
    adjust: ADJUST = Adjust.FORWARD,
    shape: Annotated[
        KlineShape,
        Field(description="rows (typed records) or columns (column arrays)."),
    ] = KlineShape.ROWS,
) -> KlineSeriesView:
    series = await get_series(secid, period, limit, adjust)
    return format_kline_series(series, shape)


@tool(
    title="Sync K-line to Parquet",
    description=(
        "Download K-line history and upsert it into the local Parquet storage, "
        "one file per instrument / period / adjustment. Storage management tool: "
        "use only when the user explicitly asks to backfill or rewrite stored "
        "history; ordinary market_get_kline updates storage automatically. Rows are "
        "merged by trading date and preserved outside any explicit overwrite, so "
        "repeats are idempotent. Re-sync 2000 bars after a dividend because qfq "
        "factors are recalculated."
    ),
    annotations=WRITE_LOCAL,
)
async def market_sync_kline(
    secid: SECID,
    period: PERIOD = Period.DAILY,
    adjust: ADJUST = Adjust.FORWARD,
    limit: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_SYNC_BARS,
            description="Bars to request; 1000 covers about four years of daily bars.",
        ),
    ] = 1000,
) -> KlineSyncReport:
    return await sync_dataset(secid, period, adjust, limit)


@tool(
    title="Read local K-line data",
    description=(
        "Storage management read: load stored K-line data without network access. "
        "Use only when the user explicitly asks to inspect storage; ordinary "
        "market_get_kline handles storage automatically. Returns the most recent limit "
        "bars (default 200), skipping offset bars from the newest when paging. "
        "metadata.num_rows_total is the full dataset height, metadata.offset skips the "
        "most recent bars, and has_more=true means older bars remain. shape=rows gives "
        "typed records, shape=columns gives column arrays for pl.DataFrame(output columns)."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def market_load_kline(
    secid: SECID,
    period: PERIOD = Period.DAILY,
    adjust: ADJUST = Adjust.FORWARD,
    limit: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_LOAD_BARS,
            description="Most recent bars to return.",
        ),
    ] = limits.DEFAULT_NUM_LOAD_BARS,
    offset: Annotated[
        JsonInteger,
        Field(
            ge=0,
            le=limits.MAX_NUM_LOAD_BARS,
            description="Skip this many of the most recent bars (next page).",
        ),
    ] = 0,
    shape: Annotated[
        KlineShape,
        Field(description="rows (typed records) or columns (column arrays)."),
    ] = KlineShape.ROWS,
) -> KlineSeriesView:
    series = await asyncio.to_thread(load_series, secid, period, adjust, limit, offset)
    return format_kline_series(series, shape)


@tool(
    title="List local datasets",
    description=(
        "Storage management index: every stored dataset identifier (secid), "
        "file path, instrument name, period, adjustment, row count, date range, "
        "file size and updated_at metadata. Use only when the user explicitly "
        "asks to inspect local storage."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def market_list_local_data() -> LocalData:
    return await list_local_data()


@tool(
    title="Stock financial report",
    description=(
        "All financial data for one A-share stock, cumulative year-to-date CNY. "
        "Returns four sections: summary (业绩报表), income (full F10 利润表: "
        "R&D, taxes, investment income, fair-value changes, other income, "
        "impairments, non-operating items, minority interest, interest "
        "expense/income), balance (F10 资产负债表: current assets/liabilities, "
        "contract items, financial assets, lease/right-of-use, deferred tax) and "
        "cashflow (F10 现金流量表: capex, taxes/interest/dividends paid and annual "
        "D&A/working-capital supplements). count is the total rows across the four "
        "sections and has_more=true means the periods cap cut them. Uses the "
        "local TTL financial snapshot cache."
    ),
    annotations=READ_ONLY,
)
async def stock_get_financial_report(
    secid: SECID,
    periods: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_FINANCIAL_PERIODS,
            description="Number of latest reports per section.",
        ),
    ] = 8,
) -> FinancialReport:
    return await get_stock_financial_report_data(secid, periods)


@tool(
    title="Stock balance-sheet detail (ROIC inputs)",
    description=(
        "Detailed balance-sheet items for one A-share stock, cumulative YTD CNY, "
        "newest first. Adds what the statement summary lacks: short/long loans, "
        "short bond payable, current portion of non-current liabilities, bond "
        "payable, lease liability, computed interest_bearing_debt and net_debt, "
        "cash, total/parent/minority equity, share capital and treasury shares "
        "— the inputs for ROIC, net debt and share-count/dilution work. Also "
        "returns current assets/liabilities, contract assets/liabilities, "
        "financial assets, CIP, intangibles, goodwill, deferred tax and "
        "right-of-use assets. Use stock_get_financial_report (F10 full statements) "
        "for NOPAT/ROIC/WACC inputs and stock_get_financial_indicators for "
        "EastMoney's own main indicators. Uses the local TTL financial snapshot cache."
    ),
    annotations=READ_ONLY,
)
async def stock_get_balance_detail(
    secid: SECID,
    periods: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_FINANCIAL_PERIODS,
            description="Number of latest reports to return.",
        ),
    ] = 8,
) -> BalanceDetail:
    return await get_stock_balance_detail_data(secid, periods)


@tool(
    title="Stock financial indicators (ROIC / tax / shares / R&D)",
    description=(
        "EastMoney F10 main financial indicators for one A-share stock, newest "
        "first: ROIC and YoY change, effective tax rate, per-share EBIT, R&D "
        "expenditure, total share count, weighted ROE, gross/net margin, "
        "interest coverage and FCFF estimates. For banks the same rows also "
        "carry net_interest_spread, net_interest_margin, non_performing_loan_ratio, "
        "loan_provision_ratio, provision_coverage_ratio, cet1_ratio, "
        "tier1_capital_ratio, capital_adequacy_ratio, overdue_loans, "
        "non_performing_loan_balance, gross_loans and total_deposits. Percentage "
        "fields are decimal ratios (0.123 = 12.3%); 关注类贷款/零售不良不在该接口，"
        "需查年报原文。EastMoney's ROIC uses its own period/formula; cross-check "
        "against a TTM ROIC computed from the detailed statements. Uses the "
        "local TTL financial snapshot cache."
    ),
    annotations=READ_ONLY,
)
async def stock_get_financial_indicators(
    secid: SECID,
    periods: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_FINANCIAL_PERIODS,
            description="Number of latest indicator periods to return.",
        ),
    ] = 8,
) -> FinancialIndicators:
    return await get_stock_financial_indicators_data(secid, periods)


@tool(
    title="Stock company profile / industry classification",
    description=(
        "EastMoney F10 basic company profile for one A-share stock: EastMoney "
        "EM2016 industry leaf path, CSRC industry, board level path and listing "
        "date. Use the first segment of em2016 for broad industry grouping; "
        "board_name_level gives the EastMoney board hierarchy."
    ),
    annotations=READ_ONLY,
)
async def stock_get_profile(secid: SECID) -> CompanyProfile:
    return await get_company_profile(secid)


@tool(
    title="Consensus forecast",
    description=(
        "Tonghuashun F10 institutional consensus forecasts by fiscal year: "
        "institution count and min/mean/max/industry-average EPS, plus "
        "min/mean/max/industry-average net profit converted to CNY. Returns "
        "the page cutoff as_of and num_lookback_months window (e.g. 6 months) so "
        "cross-validation can align other sources; the mean EPS is the "
        "sell-side consensus for forward valuation. Check institution count "
        "and window before treating it as reliable."
    ),
    annotations=READ_ONLY,
)
async def stock_get_consensus_forecast(secid: SECID) -> ConsensusForecast:
    return await get_consensus_forecast(secid)


@tool(
    title="Index constituents",
    description=(
        "Constituent stocks of one EastMoney index code, e.g. 000300 (沪深300). "
        "Use this as a broad-index sample universe for research and screening; note "
        "the rows reflect the latest recorded constituent list and do not "
        "include point-in-time membership history."
    ),
    annotations=READ_ONLY,
)
async def market_get_index_constituents(
    index_code: Annotated[
        str,
        Field(
            pattern=r"^\d{6}$",
            description="Six-digit EastMoney index code, e.g. 000300.",
        ),
    ] = "000300",
) -> IndexConstituents:
    return await market.get_index_constituents(index_code)


@tool(
    title="China treasury yield",
    description=(
        "Latest China government bond yield curve from EastMoney datacenter: "
        "2Y, 5Y, 10Y and 30Y yields as decimal ratios plus the 10Y-2Y spread, with the "
        "observation date. Use the 10Y yield as the CNY risk-free anchor for "
        "discount-rate assumptions (record the date when citing it)."
    ),
    annotations=READ_ONLY,
)
async def market_get_treasury_yield() -> TreasuryYield:
    return await get_cn_treasury_yield_data()


@tool(
    title="China treasury yield history",
    description=(
        "Historical China 10Y government bond yield series (decimal ratios, oldest "
        "first). EastMoney legacy datacenter is primary; ChinaBond official "
        "history is the fallback (source shows which served). Use start_date "
        "to bound the range; max_num_pages applies to the EastMoney primary."
    ),
    annotations=READ_ONLY,
)
async def market_get_treasury_yield_history(
    start_date: Annotated[
        Date | None,
        Field(description="Optional earliest date, e.g. 2021-01-01."),
    ] = None,
    max_num_pages: Annotated[
        JsonInteger,
        Field(ge=1, le=50, description="EastMoney history page cap (500 rows/page)."),
    ] = 20,
) -> TreasuryYieldHistoryView:
    return await get_cn_treasury_yield_history_data(start_date, max_num_pages=max_num_pages)


@tool(
    title="Stock events and disclosures",
    description=(
        "Event and disclosure histories for one A-share stock, newest first. "
        "kind=num_shareholders: 股东户数 with change vs the previous period, average "
        "holding value and shares. kind=dividend: 分红送配 plan, progress, cash "
        "dividend per 10 shares, dividend yield, bonus/transfer ratios, record "
        "and ex-dividend dates. kind=restricted_release: 限售解禁 schedule with "
        "unlock date and size, market value, share type, unlock ratios and the "
        "return 20 days before/after. has_more reports truncation. For research "
        "reports use stock_get_research_report."
    ),
    annotations=READ_ONLY,
)
async def stock_get_events(
    secid: SECID,
    kind: Annotated[
        StockEventKind,
        Field(description="num_shareholders, dividend or restricted_release."),
    ] = StockEventKind.DIVIDEND,
    limit: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_DIVIDENDS,
            description=(
                "Rows to return (num_shareholders max 40, dividend max 50, "
                "restricted_release max 50)."
            ),
        ),
    ] = 20,
) -> StockEvents:
    return await get_stock_events_data(secid, kind, limit)


@tool(
    title="Main-business segment revenue",
    description=(
        "Main-business breakdown (主营业务构成) for one A-share stock from "
        "EastMoney F10: revenue, cost, gross profit, gross margin and revenue "
        "share by product, industry and region for the latest reporting periods. "
        "Production/sales volume is not part of this endpoint. Use it for "
        "product/region mix and margin analysis instead of reading annual-report "
        "tables manually."
    ),
    annotations=READ_ONLY,
)
async def stock_get_segment_revenue(
    secid: SECID,
    periods: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_FINANCIAL_PERIODS,
            description="Number of latest reporting periods to return.",
        ),
    ] = 8,
) -> SegmentRevenue:
    return await get_stock_segment_revenue_data(secid, periods)


@tool(
    title="Stock announcements (CNINFO)",
    description=(
        "Official CNINFO (巨潮资讯) announcement search for one A-share stock, "
        "newest first: title, category, date, disclosure detail URL and PDF link. "
        "Optional keyword/date-range filters narrow the search. When parse_pdf=true "
        "(default), the latest max_num_pdfs announcements are downloaded (or reused "
        "from local cache data/stock/<secid>/announcements/<quarter>/<title>.pdf) "
        "and parsed with pdf_oxide: rows gain pdf.status plus pdf.path/pdf.num_pages/pdf.excerpt "
        "on success or pdf.error on failure. Use keyword for the announcement-list "
        "filter (title/date) "
        "and pdf_keyword for the metric/clause to centre inside the PDF excerpt "
        "(defaults to keyword). summary remains the announcement short title. "
        "When a report/announcement references another document without enough "
        "title detail, call web_search_pages first to resolve the exact title/date, "
        "then pass that title fragment + date range here."
    ),
    annotations=READ_ONLY,
)
async def stock_get_announcements(
    secid: SECID,
    limit: Annotated[
        JsonInteger,
        Field(ge=1, le=limits.MAX_NUM_ANNOUNCEMENTS, description="Announcements to return."),
    ] = 20,
    start_date: Annotated[
        Date | None,
        Field(description="Optional inclusive start date (YYYY-MM-DD)."),
    ] = None,
    end_date: Annotated[
        Date | None,
        Field(description="Optional inclusive end date (YYYY-MM-DD)."),
    ] = None,
    keyword: Annotated[
        str | None,
        Field(description="Optional title/content keyword filter."),
    ] = None,
    parse_pdf: Annotated[
        bool,
        Field(
            description=(
                "Download/cache and parse PDFs for the newest max_num_pdfs rows "
                "and return text excerpts."
            )
        ),
    ] = True,
    pdf_keyword: Annotated[
        str | None,
        Field(
            description=(
                "Keyword/clause to centre the PDF excerpt on (e.g. a metric or "
                "'对价'); defaults to keyword when omitted. It does not filter the "
                "announcement list."
            )
        ),
    ] = None,
    max_num_pdfs: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_PDFS,
            description="Maximum PDFs to download/parse per call.",
        ),
    ] = 3,
    max_num_pdf_excerpt_chars: Annotated[
        JsonInteger,
        Field(
            ge=limits.MIN_NUM_PDF_EXCERPT_CHARS,
            le=limits.MAX_NUM_PDF_EXCERPT_CHARS,
            description="Maximum characters in pdf.excerpt.",
        ),
    ] = 600,
) -> StockAnnouncements:
    return await get_stock_announcements_data(
        secid,
        limit=limit,
        start_date=start_date,
        end_date=end_date,
        keyword=keyword,
        parse_pdf=parse_pdf,
        pdf_keyword=pdf_keyword,
        max_num_pdfs=max_num_pdfs,
        max_num_pdf_excerpt_chars=max_num_pdf_excerpt_chars,
    )


@tool(
    title="Search announcement evidence (web search -> CNINFO -> PDF)",
    description=(
        "End-to-end announcement evidence workflow: 1) query the configured web "
        "search engine with company name + query + optional date filters to "
        "resolve exact announcement title/date; 2) normalize candidate titles and "
        "verify rows against CNINFO announcements; 3) download/cache the matched "
        "PDFs and extract pdf.excerpt centred on metric_keyword (pdf_oxide). "
        "Use this when a report/announcement references a document by title or "
        "announcement number and you need the missing metric/clause from the "
        "original PDF. web search hits are only discovery hints; the returned "
        "announcements and excerpts are official CNINFO evidence. Falls back to "
        "direct CNINFO title/date search when web search fails or returns no hits."
    ),
    annotations=READ_ONLY,
)
async def stock_search_announcement_evidence(
    secid: SECID,
    query: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                "Search query / title hint or metric topic, e.g. '磷矿 注入 对价' "
                "or the document title mentioned by the financial report."
            ),
        ),
    ],
    start_date: Annotated[
        Date | None,
        Field(description="Optional inclusive start date for search/announcements."),
    ] = None,
    end_date: Annotated[
        Date | None,
        Field(description="Optional inclusive end date for search/announcements."),
    ] = None,
    metric_keyword: Annotated[
        str | None,
        Field(
            description=(
                "Metric/clause keyword used to centre the PDF excerpt, e.g. '对价', "
                "'capex', '注入', '投资金额'."
            )
        ),
    ] = None,
    max_num_search_results: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_ANNOUNCEMENT_SEARCH_RESULTS,
            description="Web search results to request.",
        ),
    ] = 8,
    max_num_results: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_ANNOUNCEMENT_RESULTS,
            description="Maximum matched announcements to parse.",
        ),
    ] = 3,
    max_num_pdf_excerpt_chars: Annotated[
        JsonInteger,
        Field(
            ge=limits.MIN_NUM_PDF_EXCERPT_CHARS,
            le=limits.MAX_NUM_PDF_EXCERPT_CHARS,
            description="Maximum characters in pdf.excerpt.",
        ),
    ] = 600,
) -> AnnouncementEvidenceView:
    return await announcement_workflow.search_announcement_evidence(
        secid,
        query,
        start_date=start_date,
        end_date=end_date,
        metric_keyword=metric_keyword,
        max_num_search_results=max_num_search_results,
        max_num_results=max_num_results,
        max_num_pdf_excerpt_chars=max_num_pdf_excerpt_chars,
    )


@tool(
    title="Stock research reports",
    description=(
        "Individual-stock research reports (个股研报), newest first: institution, "
        "rating and change, analyst, EPS/PE forecasts for three years and PDF "
        "link. days limits to reports from the last N days; 0 means all history. "
        "hits is the upstream total and has_more=true means limit cut the list."
    ),
    annotations=READ_ONLY,
)
async def stock_get_research_report(
    secid: SECID,
    limit: Annotated[
        JsonInteger,
        Field(
            ge=1,
            le=limits.MAX_NUM_RESEARCH_REPORTS,
            description="Reports to return.",
        ),
    ] = 20,
    days: Annotated[
        JsonInteger,
        Field(
            ge=0,
            le=3650,
            description="Only reports from the last N days; 0 means all history.",
        ),
    ] = 0,
) -> ResearchReport:
    return await get_reports(secid, limit, days)


@tool(
    title="Board constituents",
    description=(
        "Constituent stocks of an industry or concept board with live quotes, "
        "sorted by change % desc. The board argument must be a board secid "
        "such as 90.BK0478; resolve a board name with market_search_instrument first."
    ),
    annotations=READ_ONLY,
)
async def market_get_board_stocks(
    secid: Annotated[
        SecID,
        Field(
            description="Board secid, e.g. 90.BK0478.",
            json_schema_extra={"pattern": r"^90\.BK\d{4}$"},
        ),
    ],
    limit: Annotated[
        JsonInteger,
        Field(ge=1, le=limits.MAX_NUM_BOARD_STOCKS, description="Rows to return."),
    ] = 50,
) -> BoardStocks:
    return await market.get_board_stocks(secid, limit)


@tool(
    title="Limit-up pool",
    description=(
        "涨停板池 for the current trading day, ordered by first seal time: "
        "consecutive boards, seal amount, how often the board opened, industry "
        "and limit-up statistics. EastMoney only serves the latest session."
    ),
    annotations=READ_ONLY,
)
async def market_get_limit_up_pool(
    limit: Annotated[
        JsonInteger,
        Field(ge=1, le=limits.MAX_NUM_LIMIT_UP_STOCKS, description="Rows to return."),
    ] = 100,
) -> LimitUpPool:

    return await market.get_limit_up_pool(limit)


def run() -> None:
    """Serve astock_data over stdio."""
    serve_stdio(server)


if __name__ == "__main__":
    run()
