"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date
from typing import Annotated

from pydantic import Field

from golden_duckie.core.types import BarTimestamp, SecID

from .common import AssetKind, TradeAction, TriggerOperator


@dataclass(frozen=True, slots=True)
class Position:
    """One holding. Market value = quantity × price."""

    name: Annotated[str, Field(description="Display name, e.g. 黄金积存金 or 沪深300.")]
    kind: Annotated[
        AssetKind, Field(description="Asset class: stock, fund, gold, bond, cash or other.")
    ]
    quantity: Annotated[float, Field(description="Shares for stocks/funds, grams for gold.")]
    price: Annotated[
        float,
        Field(
            description=("Price per unit: close for stocks, unit NAV for OTC funds, 元/g for gold.")
        ),
    ]
    cost_per_unit: Annotated[
        float,
        Field(description="Cost per unit in CNY; ignored when total_cost is supplied."),
    ] = 0.0
    total_cost: Annotated[
        float | None,
        Field(description=("Total cost in CNY; takes precedence over quantity × cost_per_unit.")),
    ] = None


@dataclass(frozen=True, slots=True)
class ClassFlow:
    """Current value and monthly contribution of one asset class."""

    name: Annotated[str, Field(description="Asset-class label, e.g. 黄金 or 基金.")]
    value: Annotated[float, Field(description="Current market value in CNY.")]
    monthly: Annotated[
        float, Field(description="Fixed monthly contribution in CNY; 0 for none.")
    ] = 0.0


@dataclass(frozen=True, slots=True)
class ClassTarget:
    """Target weight of one asset class for rebalance."""

    name: Annotated[
        str, Field(description="Asset-class label, matching the current ClassFlow name.")
    ]
    target_weight: Annotated[
        float, Field(ge=0, le=1, description="Target weight as a decimal ratio (0-1).")
    ]


@dataclass(frozen=True, slots=True)
class Bucket:
    """One line of a monthly cash-flow budget.

    Set exactly one bucket to balancing=True to absorb the remainder.
    """

    name: Annotated[str, Field(description="Budget line label, e.g. 生活 or 投资.")]
    amount: Annotated[
        float | None,
        Field(
            description=(
                "Monthly amount in CNY; omit for the balancing bucket, which "
                "absorbs the surplus remainder."
            )
        ),
    ] = None
    balancing: Annotated[
        bool,
        Field(description="True for the one bucket that absorbs the remainder."),
    ] = False
    note: Annotated[str, Field(description="Optional note shown in the markdown table.")] = ""


@dataclass(frozen=True, slots=True)
class TriggerRule:
    """A price/level check evaluated against a supplied close."""

    name: Annotated[str, Field(description="Trigger label, e.g. 黄金加仓.")]
    value: Annotated[float, Field(description="Current closing price or unit NAV to evaluate.")]
    level: Annotated[float, Field(gt=0, description="Threshold price or NAV.")]
    operator: Annotated[
        TriggerOperator, Field(description="Condition: below, above, at_or_below or at_or_above.")
    ]
    action: Annotated[
        str, Field(description="What to do when the trigger fires, e.g. buy or trim.")
    ]


@dataclass(frozen=True, slots=True)
class MigrationItem:
    """A position to exit in scheduled tranches."""

    name: Annotated[str, Field(description="Position label, e.g. 黄金积存金.")]
    value: Annotated[float, Field(description="Current value in CNY.")]


@dataclass(frozen=True, slots=True)
class PortfolioTotals:
    market_value: float
    cost: float
    pnl: float
    return_ratio: float | None


@dataclass(frozen=True, slots=True)
class PositionValuation:
    name: str
    kind: AssetKind
    quantity: float
    price: float
    cost_per_unit: float
    market_value: float
    cost: float
    pnl: float
    return_ratio: float | None
    weight: float


@dataclass(frozen=True, slots=True)
class KindSummary:
    kind: AssetKind
    label: str
    market_value: float
    cost: float
    pnl: float
    return_ratio: float | None
    weight: float


@dataclass(frozen=True)
class PortfolioValuation:
    ok: bool
    currency: str
    totals: PortfolioTotals
    positions: list[PositionValuation]
    by_kind: list[KindSummary]


@dataclass(frozen=True, slots=True)
class MADeviationPoint:
    timestamp: BarTimestamp
    close: float
    ma: float
    deviation: float


@dataclass(frozen=True, slots=True)
class MADeviationSeries:
    secid: SecID
    name: str
    points: list[MADeviationPoint]


@dataclass(frozen=True)
class MADeviation:
    ok: bool
    window: int
    series: list[MADeviationSeries]


@dataclass(frozen=True, slots=True)
class GlideClass:
    name: str
    value: float
    weight: float


@dataclass(frozen=True, slots=True)
class GlidePathStep:
    month: int
    total: float
    classes: list[GlideClass]


@dataclass(frozen=True)
class GlidePath:
    ok: bool
    schedule: list[GlidePathStep]


@dataclass(frozen=True, slots=True)
class RebalanceTrade:
    name: str
    action: TradeAction
    amount: float


@dataclass(frozen=True, slots=True)
class RebalancePosition:
    name: str
    current_value: float
    current_weight: float
    target_weight: float
    drift: float
    target_value: float
    trade_amount: float
    action: TradeAction
    outside_band: bool


@dataclass(frozen=True)
class RebalancePlan:
    ok: bool
    total: float
    band: float
    positions: list[RebalancePosition]
    trades: list[RebalanceTrade]


@dataclass(frozen=True, slots=True)
class CashflowBucket:
    name: str
    amount: float
    annual: float
    share: float
    balancing: bool
    note: str


@dataclass(frozen=True)
class CashflowPlan:
    ok: bool
    income: float
    expense: float
    surplus: float
    allocated: float
    unallocated: float
    buckets: list[CashflowBucket]


@dataclass(frozen=True, slots=True)
class TriggerCheckResult:
    name: str
    value: float
    level: float
    operator: TriggerOperator
    distance: float
    triggered: bool
    action: str


@dataclass(frozen=True)
class TriggerCheck:
    ok: bool
    checks: list[TriggerCheckResult]
    triggered: list[str]


@dataclass(frozen=True, slots=True)
class MigrationAllocation:
    name: str
    sell_amount: float
    remaining: float


@dataclass(frozen=True, slots=True)
class MigrationBatch:
    batch: int
    date: Date | None
    weight: float
    allocations: list[MigrationAllocation]
    total_sell: float
    total_remaining: float


@dataclass(frozen=True)
class MigrationPlan:
    ok: bool
    batches: list[MigrationBatch]
