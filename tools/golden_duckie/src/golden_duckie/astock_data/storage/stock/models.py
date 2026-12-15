"""Shared identifiers and metadata models for the stock history storage domain."""

from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from enum import StrEnum
from pathlib import Path

from golden_duckie.core.types import SecID


class StockDataset(StrEnum):
    """Dataset names under one stock's local history storage."""

    FINANCIAL_REPORT = "financial_report"
    BALANCE_DETAIL = "balance_detail"
    FINANCIAL_INDICATORS = "financial_indicators"
    DIVIDEND = "dividend"
    NUM_SHAREHOLDERS = "num_shareholders"
    RESTRICTED_RELEASE = "restricted_release"
    RESEARCH_REPORTS = "research_reports"
    FUND_FLOW = "fund_flow"
    ANNOUNCEMENTS = "announcements"
    SEGMENT_REVENUE = "segment_revenue"
    HK_VALUATION = "hk_valuation"


@dataclass(frozen=True, slots=True)
class StockDataEntry:
    """Unified index metadata item for one stock-history storage entry."""

    identifier: str
    secid: SecID
    dataset: StockDataset
    params: dict[str, int]
    updated_at: DateTime
    source: str | None
    start_date: Date | None
    end_date: Date | None
    num_rows: int | None
    path: Path
    size_kb: float | None = None
    name: str | None = None


__all__ = ["StockDataEntry", "StockDataset"]
