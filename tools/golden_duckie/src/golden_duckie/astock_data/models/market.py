"""Generated model submodule."""

from dataclasses import dataclass, field
from datetime import date as Date
from datetime import datetime as DateTime

from golden_duckie.core.types import SecID


@dataclass(frozen=True, slots=True)
class QuoteLevel:
    """One bid or ask price level from a realtime quote."""

    price: float | None
    volume: int | None


@dataclass(frozen=True)
class MarketQuote:
    ok: bool
    as_of: DateTime | None
    secid: SecID
    name: str | None
    price: float | None
    change: float | None
    change_ratio: float | None
    open: float | None
    high: float | None
    low: float | None
    prev_close: float | None
    limit_up: float | None
    limit_down: float | None
    avg_price: float | None
    volume_lots: int | None
    amount: float | None
    amount_text: str
    turnover_rate: float | None
    amplitude: float | None
    volume_ratio: float | None
    pe: float | None
    pe_ttm: float | None
    pb: float | None
    total_market_cap: int | None
    total_market_cap_text: str
    float_market_cap: int | None
    float_market_cap_text: str
    halted: bool
    source: str
    bid_levels: list[QuoteLevel] | None = None
    ask_levels: list[QuoteLevel] | None = None


@dataclass(frozen=True, slots=True)
class MetalSpotQuote:
    metal: str
    symbol: str
    name: str
    secid: SecID
    price: float | None
    change: float | None
    change_ratio: float | None
    prev_close: float | None
    low: float | None = None
    high: float | None = None


@dataclass(frozen=True)
class MetalSpotQuotes:
    ok: bool
    source: str
    unit: str
    num_quotes: int
    quotes: list[MetalSpotQuote]
    as_of: DateTime | None = None
    note: str = ""


@dataclass(frozen=True, slots=True)
class OilPoint:
    date: Date
    close: float
    settlement: float | None = None
    settlement_is_close: bool = True


@dataclass(frozen=True, slots=True)
class OilQuote:
    oil: str
    symbol: str
    name: str
    secid: SecID
    exchange: str
    unit: str
    price: float | None
    change: float | None
    change_ratio: float | None
    prev_close: float | None
    open: float | None
    high: float | None
    low: float | None
    history: list[OilPoint] | None = None


@dataclass(frozen=True)
class OilQuotes:
    ok: bool
    source: str
    num_quotes: int
    quotes: list[OilQuote]
    note: str = ""
    num_history_days: int | None = None


@dataclass(frozen=True, slots=True)
class HKValuation:
    """Latest Hong Kong equity valuation snapshot (HKD)."""

    report_date: Date | None
    report_type: str | None
    pe_ttm: float | None
    pb_ttm: float | None
    eps_ttm: float | None
    bps: float | None
    total_market_cap_hkd: float | None
    h_market_cap_hkd: float | None
    total_shares: int | None
    h_shares: int | None
    dividend_yield: float | None
    currency: str | None


@dataclass(frozen=True, slots=True)
class SnapshotQuote:
    name: str
    secid: SecID
    unit: str
    price: float | None
    change: float | None
    change_ratio: float | None
    prev_close: float | None
    open: float | None
    high: float | None
    low: float | None
    volume_lots: int | None
    amount: int | None
    amount_text: str
    as_of: DateTime | None


@dataclass(frozen=True, slots=True)
class SnapshotGroup:
    label: str
    quotes: list[SnapshotQuote]


@dataclass(frozen=True, slots=True)
class Turnover:
    sh_amount: int
    sz_amount: int
    total_amount: int
    total_text: str
    unit: str
    note: str


@dataclass(frozen=True)
class MarketSnapshot:
    ok: bool
    source: str
    num_quotes: int
    a_share_turnover: Turnover | None
    groups: dict[str, SnapshotGroup]
    missing: list[str] = field(default_factory=list)
    note: str = ""


@dataclass(frozen=True, slots=True)
class CommodityPoint:
    date: Date
    price: float


@dataclass(frozen=True, slots=True)
class CommodityPrice:
    """One spot-commodity benchmark series with 1/5/20-day changes."""

    commodity: str
    label: str
    unit: str
    source: str
    num_points: int
    num_points_available: int
    period_start: Date
    period_end: Date
    latest_price: float
    change: float | None
    change_ratio: float | None
    changes: dict[str, float]
    window_low: float
    window_high: float
    points: list[CommodityPoint]
    note: str = ""
    stale: bool = False


@dataclass(frozen=True, slots=True)
class CommoditySeries:
    points: list[CommodityPoint]
    stale: bool = False
    warning: str = ""


@dataclass(frozen=True)
class CommodityPrices:
    ok: bool
    source: str
    num_quotes: int
    quotes: list[CommodityPrice]
    note: str = ""
    stale: bool = False


@dataclass(frozen=True, slots=True)
class HostHealth:
    host: str
    num_failures: int
    cooling_down: bool
    retry_in_seconds: float | None


@dataclass(frozen=True, slots=True)
class FallbackEvent:
    at_seconds_ago: float
    context: str
    source: str
    error: str
    error_type: str = ""


@dataclass(frozen=True)
class SourceHealth:
    ok: bool
    hosts: list[HostHealth]
    fallback_events: list[FallbackEvent]
    note: str
