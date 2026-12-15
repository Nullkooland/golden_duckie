"""Per-stock historical data domain: aggregation entry points.

Layout::

    astock_data/stock/
    ├── financials.py          get_report / get_balance_detail /
    │                          get_indicators / get_company_profile /
    │                          get_equity_structure
    ├── events.py              get_events
    ├── fund_flow.py           get_flow
    └── research_reports.py    get_reports / get_consensus_forecast

Local persistence stays under ``astock_data/storage/stock/``.
"""

from golden_duckie.astock_data.stock.events import get_events
from golden_duckie.astock_data.stock.financials import (
    get_balance_detail,
    get_company_profile,
    get_equity_structure,
    get_indicators,
    get_report,
)
from golden_duckie.astock_data.stock.fund_flow import get_flow
from golden_duckie.astock_data.stock.research_reports import (
    get_consensus_forecast,
    get_reports,
)
from golden_duckie.astock_data.storage.stock import (
    StockDataEntry,
    StockDataset,
    list_data,
)

__all__ = [
    "StockDataEntry",
    "StockDataset",
    "get_balance_detail",
    "get_company_profile",
    "get_consensus_forecast",
    "get_equity_structure",
    "get_events",
    "get_flow",
    "get_indicators",
    "get_report",
    "get_reports",
    "list_data",
]
