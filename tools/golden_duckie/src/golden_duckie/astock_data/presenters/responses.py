"""Wire-level response views for astock_data results."""

from dataclasses import dataclass

from golden_duckie.astock_data.models import (
    AnnouncementEvidence,
    ColumnValue,
    ETFPremiumDiscounts,
    KlineBar,
    KlineShape,
    KlineStorageMetadata,
    TreasuryYieldHistory,
)
from golden_duckie.core.types import Adjust, Period, SecID


@dataclass(frozen=True, slots=True)
class KlineRows:
    """Wire-level K-line data as typed bar rows."""

    rows: list[KlineBar]


@dataclass(frozen=True, slots=True)
class KlineColumns:
    """Wire-level K-line data as column arrays."""

    columns: dict[str, list[ColumnValue]]


type KlineData = KlineRows | KlineColumns


@dataclass(frozen=True)
class KlineSeriesView:
    """Wire-level K-line series; layout is selected at presentation time."""

    ok: bool
    secid: SecID
    name: str | None
    period: Period
    adjust: Adjust
    shape: KlineShape
    num_bars: int
    source: str
    estimated_amount: bool
    has_more: bool
    data: KlineData
    metadata: KlineStorageMetadata | None = None


@dataclass(frozen=True)
class ETFPremiumDiscountsView(ETFPremiumDiscounts):
    markdown: str = ""


@dataclass(frozen=True)
class TreasuryYieldHistoryView(TreasuryYieldHistory):
    markdown: str = ""


@dataclass(frozen=True)
class AnnouncementEvidenceView(AnnouncementEvidence):
    markdown: str = ""


__all__ = [
    "AnnouncementEvidenceView",
    "ETFPremiumDiscountsView",
    "KlineColumns",
    "KlineData",
    "KlineRows",
    "KlineSeriesView",
    "TreasuryYieldHistoryView",
]
