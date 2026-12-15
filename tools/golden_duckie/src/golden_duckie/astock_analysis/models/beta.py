"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date
from enum import StrEnum

from golden_duckie.core.types import Period, SecID


class BetaShrinkage(StrEnum):
    """Post-estimation shrinkage method for beta."""

    AUTO = "auto"
    INDUSTRY_BAYES = "industry_bayes"
    BLUME = "blume"
    NONE = "none"


class BetaWeighting(StrEnum):
    """Observation weighting for beta regression."""

    EQUAL = "equal"
    EWMA = "ewma"


class BetaProfile(StrEnum):
    """Parameter preset for beta estimation."""

    STANDARD = "standard"
    LONG_TERM = "long_term"


class BetaSource(StrEnum):
    """Origin of the beta value used in CAPM."""

    INPUT = "input"
    LOCAL_ESTIMATE = "local_estimate"
    DEFAULT_ONE = "default_1.0_no_local_beta"


@dataclass(frozen=True, slots=True)
class BetaProvenance:
    """Structured provenance for the beta input to WACC/CAPM."""

    kind: BetaSource
    frequency: Period | None = None
    window: int | None = None
    shrinkage: BetaShrinkage | None = None
    weighting: BetaWeighting | None = None

    @property
    def label(self) -> str:
        if (
            self.kind is BetaSource.LOCAL_ESTIMATE
            and self.frequency is not None
            and self.window is not None
            and self.shrinkage is not None
            and self.weighting is not None
        ):
            return (
                f"local_{self.frequency.value}_{self.window}_"
                f"{self.shrinkage.value}_{self.weighting.value}"
            )
        return self.kind.value


@dataclass(frozen=True)
class BetaEstimate:
    """A-share beta estimate with robust inference and shrinkage diagnostics."""

    ok: bool
    secid: SecID
    name: str | None
    benchmark_secid: SecID
    frequency: Period
    window: int
    num_observations: int
    start_date: Date | None
    end_date: Date | None
    raw_beta: float | None
    adjusted_beta: float | None
    robust_beta: float | None
    standard_error: float | None
    t_stat: float | None
    r_squared: float | None
    shrinkage_method: BetaShrinkage
    shrinkage_prior: float | None
    shrinkage_weight: float | None
    zero_return_ratio: float | None
    limit_hit_ratio: float | None
    missing_ratio: float | None
    warnings: list[str]
    weighting: BetaWeighting = BetaWeighting.EQUAL
    ewma_half_life: float | None = None


@dataclass(frozen=True, slots=True)
class BetaHistoryPoint:
    """One rolling-beta observation."""

    date: Date
    beta: float


@dataclass(frozen=True, slots=True)
class BetaHistorySeries:
    """Rolling beta series plus stability summary for one frequency/window."""

    frequency: Period
    window: int
    num_points_total: int
    num_points_returned: int
    truncated: bool
    first_date: Date | None
    last_date: Date | None
    latest_beta: float | None
    beta_min: float | None
    beta_max: float | None
    beta_mean: float | None
    beta_std: float | None
    num_sign_flips: int
    num_points_positive: int
    num_points_negative: int
    latest_r2: float | None
    r2_min: float | None
    r2_max: float | None
    latest_se: float | None
    latest_t_stat: float | None
    num_observations_latest: int
    points: list[BetaHistoryPoint]


@dataclass(frozen=True)
class BetaHistory:
    """Rolling beta histories and stability diagnostics from local prices."""

    ok: bool
    secid: SecID
    name: str | None
    benchmark_secid: SecID
    series: list[BetaHistorySeries]
    cross_frequency_diff: float | None
    cross_frequency_note: str
    warnings: list[str]
