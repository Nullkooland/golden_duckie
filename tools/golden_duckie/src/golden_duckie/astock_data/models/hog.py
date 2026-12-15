"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date

from .common import HogProduct
from .fund import DateRange


@dataclass(frozen=True, slots=True)
class HogPoint:
    date: Date
    price: float


@dataclass(frozen=True, slots=True)
class HogLatest:
    date: Date
    price: float
    change: float | None
    change_ratio: float | None


@dataclass(frozen=True, slots=True)
class HogWindow:
    low: float
    low_date: Date
    high: float
    high_date: Date


@dataclass(frozen=True)
class HogPrice:
    ok: bool
    source: str
    product: HogProduct
    label: str
    unit: str
    num_points: int
    num_points_available: int
    period: DateRange
    latest: HogLatest
    changes: dict[str, float]
    window: HogWindow
    points: list[HogPoint]
    stale: bool = False
