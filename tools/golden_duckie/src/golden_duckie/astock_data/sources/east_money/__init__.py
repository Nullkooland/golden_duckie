"""EastMoney provider adapter package."""

from . import (
    events,
    financials,
    fund,
    fund_flow,
    hk,
    instruments,
    kline,
    market,
    quotes,
    research,
    transport,
    treasury,
)
from .common import (
    DATACENTER_SOURCE,
    FUTURES_MARKET_IDS,
    OIL_SOURCE,
    PUSH2_STATUS,
    REPORT_BALANCE_DETAIL,
    REPORT_FINANCIAL,
    REPORT_FINANCIAL_INDICATORS,
    SEARCH_ALLOWED_CLASSES,
    SHORT_NAME,
    SNAPSHOT_SOURCE,
    SOURCE_KEY,
    SOURCE_NAME,
    SPOT_METAL_SOURCE,
    STATEMENT_REPORTS,
)
from .events import fetch_dividend_history, fetch_stock_events
from .financials import (
    fetch_balance_detail,
    fetch_company_profile,
    fetch_equity_structure,
    fetch_equity_structure_history,
    fetch_financial_indicators,
    fetch_financial_report,
    fetch_segment_revenue,
)
from .fund import fetch_nav_history
from .fund_flow import (
    fetch_main_fund_rank,
    fetch_market_fund_flow,
    fetch_stock_fund_flow,
)
from .hk import fetch_hk_valuation
from .instruments import fetch_instrument_suggestions
from .kline import fetch_kline
from .market import (
    fetch_board_stocks,
    fetch_index_constituents,
    fetch_limit_up_pool,
)
from .quotes import fetch_hkd_cny_rate, fetch_quote, fetch_quotes
from .research import fetch_research_reports
from .treasury import (
    fetch_cn_treasury_yield,
    fetch_cn_treasury_yield_history,
    fetch_us_treasury_yield_latest,
)

__all__ = [
    "DATACENTER_SOURCE",
    "FUTURES_MARKET_IDS",
    "OIL_SOURCE",
    "PUSH2_STATUS",
    "REPORT_BALANCE_DETAIL",
    "REPORT_FINANCIAL",
    "REPORT_FINANCIAL_INDICATORS",
    "SEARCH_ALLOWED_CLASSES",
    "SHORT_NAME",
    "SNAPSHOT_SOURCE",
    "SOURCE_KEY",
    "SOURCE_NAME",
    "SPOT_METAL_SOURCE",
    "STATEMENT_REPORTS",
    "events",
    "fetch_balance_detail",
    "fetch_board_stocks",
    "fetch_cn_treasury_yield",
    "fetch_cn_treasury_yield_history",
    "fetch_company_profile",
    "fetch_dividend_history",
    "fetch_equity_structure",
    "fetch_equity_structure_history",
    "fetch_financial_indicators",
    "fetch_financial_report",
    "fetch_hk_valuation",
    "fetch_hkd_cny_rate",
    "fetch_index_constituents",
    "fetch_instrument_suggestions",
    "fetch_kline",
    "fetch_limit_up_pool",
    "fetch_main_fund_rank",
    "fetch_market_fund_flow",
    "fetch_nav_history",
    "fetch_quote",
    "fetch_quotes",
    "fetch_research_reports",
    "fetch_segment_revenue",
    "fetch_stock_events",
    "fetch_stock_fund_flow",
    "fetch_us_treasury_yield_latest",
    "financials",
    "fund",
    "fund_flow",
    "hk",
    "instruments",
    "kline",
    "market",
    "quotes",
    "research",
    "transport",
    "treasury",
]
