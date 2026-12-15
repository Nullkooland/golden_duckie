"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime

from golden_duckie.core.types import SecID

from .common import ETFKind, FundCode, PremiumSource


@dataclass(frozen=True, slots=True)
class FundNavPoint:
    date: Date
    nav: float
    cum_nav: float | None
    daily_return: float | None


@dataclass(frozen=True, slots=True)
class DateRange:
    """Inclusive date range of a returned data window."""

    start_date: Date
    end_date: Date

    def __post_init__(self) -> None:
        if self.start_date > self.end_date:
            raise ValueError(f"date range start {self.start_date} is after end {self.end_date}")


@dataclass(frozen=True, slots=True)
class FundNavWindow(DateRange):
    low: float
    low_date: Date
    high: float
    high_date: Date


@dataclass(frozen=True)
class FundNavSeries:
    ok: bool
    source: str
    secid: SecID
    name: str | None
    unit: str
    num_points: int
    num_points_available: int
    latest: FundNavPoint
    changes: dict[str, float]
    window: FundNavWindow
    points: list[FundNavPoint]
    stale: bool = False


@dataclass(frozen=True, slots=True)
class ETFPremiumDiscountRecord:
    fund_id: FundCode | None
    name: str | None
    index_name: str | None
    price: float | None
    pre_close: float | None
    change_ratio: float | None
    fund_nav: float | None
    nav_date: Date | None
    iopv: float | None
    iopv_date: Date | None
    premium_discount: float | None
    premium_discount_source: PremiumSource | None
    apply_status: str
    as_of: DateTime | None


@dataclass(frozen=True)
class ETFPremiumDiscounts:
    ok: bool
    source: str
    kind: ETFKind
    guest: bool
    num_funds_available: int | None
    num_funds: int
    funds: list[ETFPremiumDiscountRecord]
    has_more: bool = False
    note: str = ""
