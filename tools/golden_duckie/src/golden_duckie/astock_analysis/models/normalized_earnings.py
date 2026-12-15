"""Cyclical-stock normalized earnings models."""

from dataclasses import dataclass, field
from datetime import date as Date
from enum import StrEnum

from golden_duckie.astock_data.models import CompanyType
from golden_duckie.core.types import SecID


class NormalizedEarningsStatus(StrEnum):
    """Data sufficiency and warning state of a normalized-earnings analysis."""

    OK = "ok"
    WARN = "warn"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True)
class NormalizedEarningsYear:
    """One fiscal year in the normalized-earnings window."""

    fiscal_year: int
    net_profit: float
    revenue: float | None
    eps: float | None
    roe: float | None
    gross_margin: float | None
    operating_cashflow: float | None
    capital_expenditure: float | None
    free_cash_flow: float | None
    cash_conversion: float | None
    dividend_per_share: float | None
    payout_ratio: float | None


@dataclass(frozen=True, slots=True)
class NormalizedEarningsScenario:
    """One annual-profit scenario translated into PE and dividend yield."""

    label: str
    net_profit: float
    eps: float | None
    pe: float | None
    dividend_per_share: float | None
    dividend_yield: float | None


@dataclass(frozen=True)
class NormalizedEarnings:
    """Normalized earnings and dividend analysis for a cyclical stock."""

    ok: bool
    secid: SecID
    status: NormalizedEarningsStatus
    name: str | None
    industry: CompanyType | None
    currency: str
    as_of: Date
    price: float
    market_cap: float
    shares: float
    reported_shares: float | None
    num_lookback_years: int
    years: list[NormalizedEarningsYear]
    warnings: list[str] = field(default_factory=list)
    latest_annual_net_profit: float | None = None
    latest_annual_eps: float | None = None
    latest_annual_pe: float | None = None
    ttm_net_profit: float | None = None
    ttm_eps: float | None = None
    ttm_pe: float | None = None
    normalized_net_profit: float | None = None
    normalized_eps: float | None = None
    normalized_pe: float | None = None
    median_net_profit: float | None = None
    median_eps: float | None = None
    median_pe: float | None = None
    current_dividend_per_share: float | None = None
    current_dividend_yield: float | None = None
    historical_payout_ratio: float | None = None
    adopted_payout_ratio: float | None = None
    normalized_dividend_per_share: float | None = None
    normalized_dividend_yield: float | None = None
    normalized_fcf: float | None = None
    normalized_fcf_yield: float | None = None
    cumulative_fcf: float | None = None
    normalized_ocf_to_net_profit: float | None = None
    current_vs_normalized_profit: float | None = None
    low_pe_trap: bool = False
    high_dividend_yield_trap: bool = False
    cyclical: bool = False
    scenarios: list[NormalizedEarningsScenario] = field(default_factory=list)

    def __post_init__(self) -> None:
        expected_ok = self.status is not NormalizedEarningsStatus.INSUFFICIENT
        if self.ok is not expected_ok:
            raise ValueError("ok must be True unless status is insufficient")
