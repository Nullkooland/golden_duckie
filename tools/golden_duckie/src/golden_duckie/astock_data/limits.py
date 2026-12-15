"""Bounds every data-source limit shares with its callers.

The MCP layer declares ``Field(le=...)`` from these constants and the source
layer re-checks them, so the advertised schema and the runtime guard can never
drift.
"""

from golden_duckie.core.errors import InvalidInputError

MAX_NUM_KLINE_BARS = 1000
MAX_NUM_SYNC_BARS = 5000
MAX_NUM_LOAD_BARS = 100_000
DEFAULT_NUM_LOAD_BARS = 200
MAX_NUM_SEARCH_HITS = 20
MAX_NUM_FUND_NAV_DAYS = 2000
MAX_NUM_HOG_DAYS = 400
MAX_NUM_ETFS = 100
MAX_NUM_RANK_ROWS = 100
MAX_NUM_SECTOR_FLOWS = 50
MAX_NUM_RESEARCH_REPORTS = 300
MAX_NUM_FINANCIAL_PERIODS = 40
MAX_NUM_STOCK_FLOW_DAYS = 120
MAX_NUM_SHAREHOLDERS = 40
MAX_NUM_DIVIDENDS = 50
MAX_NUM_RESTRICTED_RELEASES = 50
MAX_NUM_BOARD_STOCKS = 500
MAX_NUM_LIMIT_UP_STOCKS = 300
MAX_NUM_ANNOUNCEMENTS = 50
MAX_NUM_PDFS = 20
MAX_NUM_ANNOUNCEMENT_SEARCH_RESULTS = 20
MAX_NUM_ANNOUNCEMENT_RESULTS = 10
MIN_NUM_PDF_EXCERPT_CHARS = 100
MAX_NUM_PDF_EXCERPT_CHARS = 2000
MAX_NUM_COMMODITY_DAYS = 120
SNAPSHOT_CACHE_TTL_SECONDS = 21600.0


def check_limit(value: int, maximum: int, field: str = "limit") -> int:
    """Reject values outside 1..maximum with an actionable message."""
    if not 1 <= value <= maximum:
        raise InvalidInputError(f"{field} must be between 1 and {maximum}.")
    return value


__all__ = [
    "DEFAULT_NUM_LOAD_BARS",
    "MAX_NUM_ANNOUNCEMENTS",
    "MAX_NUM_ANNOUNCEMENT_RESULTS",
    "MAX_NUM_ANNOUNCEMENT_SEARCH_RESULTS",
    "MAX_NUM_BOARD_STOCKS",
    "MAX_NUM_DIVIDENDS",
    "MAX_NUM_ETFS",
    "MAX_NUM_FINANCIAL_PERIODS",
    "MAX_NUM_FUND_NAV_DAYS",
    "MAX_NUM_HOG_DAYS",
    "MAX_NUM_KLINE_BARS",
    "MAX_NUM_LIMIT_UP_STOCKS",
    "MAX_NUM_LOAD_BARS",
    "MAX_NUM_PDFS",
    "MAX_NUM_PDF_EXCERPT_CHARS",
    "MAX_NUM_RANK_ROWS",
    "MAX_NUM_RESEARCH_REPORTS",
    "MAX_NUM_RESTRICTED_RELEASES",
    "MAX_NUM_SEARCH_HITS",
    "MAX_NUM_SECTOR_FLOWS",
    "MAX_NUM_SHAREHOLDERS",
    "MAX_NUM_STOCK_FLOW_DAYS",
    "MAX_NUM_SYNC_BARS",
    "MIN_NUM_PDF_EXCERPT_CHARS",
    "SNAPSHOT_CACHE_TTL_SECONDS",
    "check_limit",
]
