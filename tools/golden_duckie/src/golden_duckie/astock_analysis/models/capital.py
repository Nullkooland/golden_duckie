"""Generated model submodule."""

from dataclasses import dataclass, field
from datetime import date as Date
from datetime import datetime
from enum import StrEnum

from golden_duckie.astock_data.models import CompanyType
from golden_duckie.core.types import SecID

from .beta import BetaProvenance


class CapitalReturnStatus(StrEnum):
    """Applicability of NOPAT/ROIC/WACC for the company."""

    OK = "ok"
    NOT_APPLICABLE = "not_applicable"
    INSUFFICIENT_DATA = "insufficient_data"


class NOPATBasis(StrEnum):
    """Which EBIT definition backs NOPAT/ROIC."""

    CORE = "operating_profit_plus_finance_expense_minus_core_exclusions"
    REPORTED = "operating_profit_plus_finance_expense"
    NOT_APPLICABLE = "not_applicable"
    NONE = "none"


class TaxRateSource(StrEnum):
    """Origin of the effective tax rate used for NOPAT/WACC."""

    TTM_EFFECTIVE = "ttm_effective"
    STATUTORY_25PCT = "statutory_25pct"
    NOT_APPLICABLE = "not_applicable"
    NONE = "none"


class CostOfDebtSource(StrEnum):
    """Origin of the pre-tax cost of debt used in WACC."""

    INPUT = "input"
    INTEREST_EXPENSE_OVER_AVG_INTEREST_BEARING_DEBT = (
        "interest_expense_over_avg_interest_bearing_debt"
    )
    RISK_FREE_PLUS_150BP_FALLBACK = "risk_free_plus_150bp_fallback"
    MISSING_INTEREST_EXPENSE = "missing_interest_expense"
    NOT_APPLICABLE_NO_DEBT = "not_applicable_no_debt"
    NOT_APPLICABLE = "not_applicable"
    NONE = "none"


class CapitalWarningSeverity(StrEnum):
    """Severity level attached to a capital-return warning."""

    INFO = "info"
    WARNING = "warning"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True, slots=True)
class CapitalWarning:
    """One capital-return warning code with severity and a readable explanation."""

    code: str
    severity: CapitalWarningSeverity
    message: str
    detail: str = ""


@dataclass(frozen=True)
class NOPAT_ROIC:
    """TTM NOPAT / ROIC plus annual and normalized cross-checks."""

    ok: bool
    secid: SecID
    name: str | None
    as_of: Date | None
    industry: CompanyType | None
    status: CapitalReturnStatus
    nopat_basis: NOPATBasis
    ebit_ttm: float | None
    ebit_reported_ttm: float | None
    ebit_core_ttm: float | None
    effective_tax_rate: float | None
    tax_rate_source: TaxRateSource
    nopat_ttm: float | None
    invested_capital_end: float | None
    invested_capital_avg: float | None
    roic_ttm: float | None
    roic_fy: float | None
    roic_normalized: float | None
    warnings: list[str]
    warning_details: list[CapitalWarning] = field(default_factory=list)


@dataclass(frozen=True)
class WACC:
    """WACC from market equity, book interest-bearing debt and CAPM inputs."""

    ok: bool
    secid: SecID
    name: str | None
    as_of: Date | None
    industry: CompanyType | None
    status: CapitalReturnStatus
    risk_free: float | None
    equity_risk_premium: float
    beta: float | None
    beta_source: BetaProvenance
    cost_of_equity: float | None
    cost_of_debt: float | None
    cost_of_debt_source: CostOfDebtSource
    effective_tax_rate: float | None
    market_value_equity: float | None
    interest_bearing_debt: float | None
    equity_weight: float | None
    debt_weight: float | None
    wacc: float | None
    warnings: list[str]
    warning_details: list[CapitalWarning] = field(default_factory=list)


@dataclass(frozen=True)
class CapitalReturn:
    """Combined ROIC/NOPAT/WACC analysis result."""

    ok: bool
    secid: SecID
    name: str | None
    roic: NOPAT_ROIC
    wacc: WACC


@dataclass(frozen=True, slots=True)
class CapitalSensitivityScenario:
    """One ROIC-minus-WACC sensitivity scenario."""

    driver: str
    scenario: str
    is_baseline: bool
    beta: float
    erp: float
    risk_free: float
    cost_of_debt: float | None
    cost_of_equity: float | None
    wacc: float
    roic_wacc_ttm: float | None
    roic_wacc_fy: float | None
    roic_wacc_normalized: float | None


@dataclass(frozen=True)
class CapitalSensitivity:
    """WACC / ROIC sensitivity table around the current capital-return inputs."""

    ok: bool
    secid: SecID
    name: str | None
    as_of: Date | None
    industry: CompanyType | None
    status: CapitalReturnStatus
    roic_ttm: float | None
    roic_fy: float | None
    roic_normalized: float | None
    baseline_wacc: float | None
    baseline_cost_of_equity: float | None
    baseline_roic_wacc_ttm: float | None
    wacc_min: float | None
    wacc_max: float | None
    scenarios: list[CapitalSensitivityScenario]
    warnings: list[str]


@dataclass(frozen=True)
class AHShareSnapshot:
    """A/H dual-listed quote snapshot read from a stock doc's hk_secid."""

    ok: bool
    secid: SecID
    hk_secid: SecID
    name: str | None
    is_ah_tagged: bool
    a_name: str | None
    a_price: float | None
    a_currency: str
    a_change_ratio: float | None
    a_pe_ttm: float | None
    a_pb: float | None
    a_market_cap: float | None
    h_name: str | None
    h_price: float | None
    h_currency: str
    h_change_ratio: float | None
    h_pe_ttm: float | None
    h_pb: float | None
    h_market_cap: float | None
    raw_price_ratio: float | None
    as_of: datetime | None
    note: str
    hkd_cny_rate: float | None = None
    h_price_cny: float | None = None
    a_h_premium: float | None = None
    a_shares: float | None = None
    h_shares: float | None = None
    a_market_cap_cny: float | None = None
    h_market_cap_cny: float | None = None
    combined_market_cap_cny: float | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AHMarketMetrics:
    """Pure FX-adjusted A/H price, premium and market-cap metrics."""

    raw_price_ratio: float | None
    h_price_cny: float | None
    a_h_premium: float | None
    a_market_cap_cny: float | None
    h_market_cap_cny: float | None
    combined_market_cap_cny: float | None
