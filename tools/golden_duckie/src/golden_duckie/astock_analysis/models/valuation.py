"""Generated model submodule."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from pydantic import Field


class TerminalStatus(StrEnum):
    """Validity of the Gordon terminal-value model."""

    OK = "ok"
    WARN = "warn"
    INVALID = "invalid"


class GrowthStatus(StrEnum):
    """Interpretation of the reverse-engineered perpetual growth rate."""

    OK = "ok"
    NEGATIVE = "negative"
    ABOVE_R = "above_r"
    ABOVE_ROIC = "above_roic"
    UNSTABLE = "unstable"
    NOT_COMPUTED = "not_computed"


@dataclass(frozen=True)
class TerminalValue:
    ok: bool
    eps: float
    roic: float
    growth: float
    discount_rate: float
    currency: str
    price: float | None
    status: TerminalStatus
    pe: float | None
    value_per_share: float | None
    upside: float | None
    retention: float | None
    payout: float | None
    spread: float | None
    message: str


@dataclass(frozen=True)
class ImpliedExpectations:
    ok: bool
    price: float
    eps: float
    num_years: int
    currency: str
    current_pe: float | None
    discount_rate: float
    roic: float | None
    implied_perpetual_growth: float | None
    perpetual_growth_status: GrowthStatus
    explicit_growth: float | None
    implied_exit_pe: float | None
    given_exit_pe: float | None
    implied_eps_cagr: float | None
    message: str


class VerificationStatus(StrEnum):
    """Outcome of a deterministic valuation / cross-source verification."""

    OK = "ok"
    WARN = "warn"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class CrossSource:
    """One independently fetched value for the same financial field."""

    source: Annotated[str, Field(description="Source label, e.g. 年报 or 研报.")]
    value: Annotated[float, Field(description="Reported numeric value in the named unit.")]


@dataclass(frozen=True)
class MarketCapVerification:
    ok: bool
    price: float
    shares: float
    calculated_market_cap: float
    reported_market_cap: float
    deviation: float | None
    currency: str
    status: VerificationStatus
    message: str


@dataclass(frozen=True)
class ValuationRatiosVerification:
    ok: bool
    price: float
    eps: float | None
    pe_ttm: float | None
    earnings_yield: float | None
    bvps: float | None
    pb: float | None
    roe: float | None
    fcf_per_share: float | None
    p_fcf: float | None
    fcf_yield: float | None
    dividend_per_share: float | None
    dividend_yield: float | None


@dataclass(frozen=True, slots=True)
class CrossValidationCheck:
    source: str
    value: float
    deviation: float | None
    status: VerificationStatus


@dataclass(frozen=True)
class CrossValidation:
    ok: bool
    field: str
    unit: str
    tolerance: float
    consensus: float
    all_consistent: bool
    checks: list[CrossValidationCheck]


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    name: str
    growth: float
    exit_pe: float
    target_eps: float
    target_price: float
    upside: float


@dataclass(frozen=True)
class ScenarioValuation:
    ok: bool
    price: float
    eps: float
    num_years: int
    currency: str
    scenarios: list[ScenarioResult]


@dataclass(frozen=True)
class ArithmeticEvaluation:
    ok: bool
    expression: str
    value: float
    value_text: str
