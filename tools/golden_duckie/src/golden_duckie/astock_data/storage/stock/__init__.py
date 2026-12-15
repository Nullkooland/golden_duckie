"""Unified per-stock historical data domain.

Submodules store schemas independently under ``stock/<secid>/`` and
share a single index item model. ``list_data(secid)`` merges the index
entries from financial snapshots, corporate events and research reports.
"""

from golden_duckie.astock_data.storage.stock import (
    announcements,
    events,
    financials,
    fund_flow,
    hk_valuation,
    research_reports,
    segment_revenue,
)
from golden_duckie.astock_data.storage.stock.models import StockDataEntry, StockDataset
from golden_duckie.core.types import SecID


def list_data(secid: SecID) -> list[StockDataEntry]:
    """Unified index of every stored history entry for one stock."""
    entries = [
        *financials.list_snapshots(secid),
        *events.list_events(secid),
        *fund_flow.list_entries(secid),
        *research_reports.list_reports(secid),
        *announcements.list_announcements(secid),
        *segment_revenue.list_segment_revenue(secid),
        *hk_valuation.list_hk_valuations(secid),
    ]
    entries.sort(key=lambda entry: (entry.dataset.value, entry.identifier))
    return entries


__all__ = [
    "StockDataEntry",
    "StockDataset",
    "announcements",
    "events",
    "financials",
    "fund_flow",
    "hk_valuation",
    "list_data",
    "research_reports",
    "segment_revenue",
]
