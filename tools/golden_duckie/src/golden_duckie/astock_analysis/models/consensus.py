"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime
from enum import StrEnum

from golden_duckie.astock_data.models import FiscalQuarter
from golden_duckie.core.types import SecID


class PriceAlignmentStatus(StrEnum):
    """Whether the quote date aligns with the consensus effective date."""

    ALIGNED = "aligned"
    MISALIGNED = "misaligned"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ResearchForecastYearAggregate:
    """Aligned research-report EPS consensus for one fiscal year."""

    year: int
    num_institutions: int
    eps_mean: float | None
    eps_median: float | None
    eps_min: float | None
    eps_max: float | None
    latest_report_date: Date | None


@dataclass(frozen=True)
class ResearchForecastAggregate:
    """Same-window, deduplicated research-report consensus."""

    ok: bool
    secid: SecID
    name: str | None
    as_of: Date
    num_lookback_months: int
    window_start: Date
    num_reports_all: int
    num_reports_in_window: int
    num_institutions_unique: int
    num_reports_skipped_before_window: int
    num_reports_skipped_after_as_of: int
    num_reports_skipped_missing_date: int
    earliest_report_date: Date | None
    latest_report_date: Date | None
    years: list[ResearchForecastYearAggregate]
    warnings: list[str]


@dataclass(frozen=True, slots=True)
class LocalFinancialBaseline:
    """Point-in-time local financial summary baseline."""

    period: FiscalQuarter | None
    report_date: Date | None
    notice_date: Date | None
    eps: float | None
    revenue: float | None
    net_profit: float | None
    revenue_yoy: float | None
    net_profit_yoy: float | None
    roe: float | None
    bps: float | None


@dataclass(frozen=True, slots=True)
class ConsensusComparisonYear:
    """Primary consensus versus same-window secondary research forecasts."""

    year: int
    num_institutions_primary: int | None
    primary_eps_mean: float | None
    primary_eps_min: float | None
    primary_eps_max: float | None
    num_institutions_secondary: int | None
    secondary_eps_mean: float | None
    secondary_eps_median: float | None
    secondary_eps_min: float | None
    secondary_eps_max: float | None
    mean_diff: float | None
    median_diff: float | None
    primary_forward_pe: float | None
    secondary_forward_pe: float | None


class ExplicitGrowthMethod(StrEnum):
    """Which consensus method produced the explicit-growth assumption."""

    PRIMARY_CONSENSUS = "primary_consensus"
    SECONDARY_CONSENSUS = "secondary_consensus"
    HISTORICAL_EPS = "historical_eps"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class ExplicitGrowthBasis:
    """Adopted explicit-growth assumption for implied-expectations calculations."""

    value: float | None
    raw_growth: float | None
    cap: float
    factor: float
    method: ExplicitGrowthMethod
    num_institutions: int | None
    min_num_institutions: int
    basis_years: tuple[int, ...]
    note: str


@dataclass(frozen=True)
class ForecastComparison:
    """Same-basis comparison of two consensus sources and local financial data."""

    ok: bool
    secid: SecID
    name: str | None
    primary_as_of: Date | None
    num_lookback_months_primary: int | None
    effective_as_of: Date
    num_lookback_months: int
    window_start: Date
    secondary: ResearchForecastAggregate
    comparison: list[ConsensusComparisonYear]
    latest_summary: LocalFinancialBaseline | None
    latest_annual: LocalFinancialBaseline | None
    price: float | None
    price_as_of: datetime | None
    price_date_alignment: PriceAlignmentStatus
    warnings: list[str]
    explicit_growth: ExplicitGrowthBasis | None = None
