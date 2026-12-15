"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date

from golden_duckie.core.types import SecID


@dataclass(frozen=True)
class TreasuryYield:
    """Latest China government bond yield curve points, as decimal ratios."""

    ok: bool
    source: str
    date: Date | None
    y2: float | None
    y5: float | None
    y10: float | None
    y30: float | None
    spread_10y_2y: float | None


@dataclass(frozen=True, slots=True)
class TreasuryYieldPoint:
    """One historical China 10Y government bond yield observation (decimal ratio)."""

    date: Date
    y10: float


@dataclass(frozen=True)
class TreasuryYieldHistory:
    """Historical China 10Y government bond yield series."""

    ok: bool
    source: str
    start_date: Date | None
    end_date: Date | None
    num_points: int
    points: list[TreasuryYieldPoint]


@dataclass(frozen=True, slots=True)
class IndexPePoint:
    """One daily official index valuation observation (rolling PE)."""

    date: Date
    pe_ttm: float | None
    close: float | None


@dataclass(frozen=True, slots=True)
class IndexConstituentRecord:
    secid: SecID
    code: str
    name: str | None
    trade_date: Date | None


@dataclass(frozen=True)
class IndexConstituents:
    ok: bool
    source: str
    index_code: str
    index_name: str | None
    num_constituents: int
    constituents: list[IndexConstituentRecord]


@dataclass(frozen=True)
class FXRate:
    """Latest HKD/CNY central-parity rate from EastMoney K-line."""

    ok: bool
    source: str
    secid: SecID
    date: Date | None
    rate: float | None
