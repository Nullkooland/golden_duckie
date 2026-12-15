"""Portfolio arithmetic.

Pure functions only: no network, no file writes. Market prices are supplied by
the caller (normally from astock_data); this module never fetches them.

Conventions
-----------
* Money is CNY, rounded to 2 decimals.
* market value = quantity × price; cost = quantity × cost_per_unit.
* Weights are market-value weights including cash.
* Percentages/weights are decimal ratios (0.1234 means 12.34%).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date as Date

import polars as pl

from golden_duckie.astock_data.instruments import get_name
from golden_duckie.astock_data.kline import load_local_frame
from golden_duckie.core.errors import DatasetNotFoundError, InvalidInputError
from golden_duckie.core.parse import parse_bar_timestamp
from golden_duckie.core.rounding import (
    BOUNDARY_EPS,
    ZERO_EPS,
    is_near_zero,
    round_money,
    round_percent,
    round_unit,
)
from golden_duckie.core.types import Adjust, Period, SecID
from golden_duckie.core.views import build_view
from golden_duckie.portfolio.models import (
    AssetKind,
    Bucket,
    CashflowBucket,
    CashflowPlan,
    ClassFlow,
    ClassTarget,
    GlideClass,
    GlidePath,
    GlidePathStep,
    KindSummary,
    MADeviation,
    MADeviationPoint,
    MADeviationSeries,
    MigrationAllocation,
    MigrationBatch,
    MigrationItem,
    MigrationPlan,
    PortfolioTotals,
    PortfolioValuation,
    Position,
    PositionValuation,
    RebalancePlan,
    RebalancePosition,
    RebalanceTrade,
    TradeAction,
    TriggerCheck,
    TriggerCheckResult,
    TriggerOperator,
    TriggerRule,
)
from golden_duckie.portfolio.presenters import calc as presenter
from golden_duckie.portfolio.presenters.responses import (
    CashflowPlanView,
    GlidePathView,
    MADeviationView,
    MigrationPlanView,
    PortfolioValuationView,
    RebalancePlanView,
    TriggerCheckView,
)


@dataclass(frozen=True, slots=True)
class _ValuedPosition:
    name: str
    kind: AssetKind
    quantity: float
    price: float
    cost: float
    market_value: float
    pnl: float


@dataclass(frozen=True, slots=True)
class _FlowSchedule:
    name: str
    value: float
    monthly: float


_KIND_LABELS = {
    AssetKind.STOCK: "股票",
    AssetKind.FUND: "基金",
    AssetKind.GOLD: "黄金",
    AssetKind.BOND: "债券",
    AssetKind.CASH: "现金",
    AssetKind.OTHER: "其他",
}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if not is_near_zero(denominator) else 0.0


# --------------------------------------------------------------------------- #
# valuation
# --------------------------------------------------------------------------- #
def calculate_valuation(positions: list[Position], cash: float = 0.0) -> PortfolioValuationView:
    """Value holdings and aggregate them by asset class."""
    if cash < 0:
        raise InvalidInputError("cash must be >= 0")

    valued: list[_ValuedPosition] = []
    for position in positions:
        name = position.name.strip()
        if not name:
            raise InvalidInputError("each position needs a name")
        kind = AssetKind(position.kind)
        quantity = position.quantity
        price = position.price
        cost_per_unit = position.cost_per_unit
        total_cost = position.total_cost
        if quantity < 0:
            raise InvalidInputError(f"{name}: quantity must be >= 0")
        if price < 0 or cost_per_unit < 0:
            raise InvalidInputError(f"{name}: price and cost_per_unit must be >= 0")
        market_value = quantity * price
        # total_cost wins when supplied (OTC funds track total cost, not cost/unit)
        cost = total_cost if total_cost is not None else quantity * cost_per_unit
        if cost < 0:
            raise InvalidInputError(f"{name}: total_cost must be >= 0")
        valued.append(
            _ValuedPosition(
                name=name,
                kind=kind,
                quantity=quantity,
                price=price,
                cost=cost,
                market_value=market_value,
                pnl=market_value - cost,
            )
        )

    if cash > 0:
        cash_value = cash
        valued.append(
            _ValuedPosition(
                name="现金",
                kind=AssetKind.CASH,
                quantity=cash_value,
                price=1.0,
                cost=cash_value,
                market_value=cash_value,
                pnl=0.0,
            )
        )

    total_market_value = sum((row.market_value for row in valued), 0.0)
    total_cost = sum((row.cost for row in valued), 0.0)

    kind_totals: dict[AssetKind, tuple[float, float]] = {}
    for row in valued:
        old_market_value, old_cost = kind_totals.get(row.kind, (0.0, 0.0))
        kind_totals[row.kind] = (old_market_value + row.market_value, old_cost + row.cost)

    position_results = [
        PositionValuation(
            name=row.name,
            kind=row.kind,
            quantity=row.quantity,
            price=round_unit(row.price) if not is_near_zero(row.price) else 0.0,
            cost_per_unit=(
                round_unit(_ratio(row.cost, row.quantity))
                if not is_near_zero(row.quantity)
                else 0.0
            ),
            market_value=round_money(row.market_value),
            cost=round_money(row.cost),
            pnl=round_money(row.pnl),
            return_ratio=(
                round_percent(_ratio(row.pnl, row.cost)) if not is_near_zero(row.cost) else None
            ),
            weight=round_percent(_ratio(row.market_value, total_market_value)),
        )
        for row in valued
    ]

    kind_summaries = [
        KindSummary(
            kind=kind,
            label=_KIND_LABELS.get(kind, "其他"),
            market_value=round_money(bucket_market_value),
            cost=round_money(bucket_cost),
            pnl=round_money(bucket_market_value - bucket_cost),
            return_ratio=(
                round_percent(_ratio(bucket_market_value - bucket_cost, bucket_cost))
                if not is_near_zero(bucket_cost)
                else None
            ),
            weight=round_percent(_ratio(bucket_market_value, total_market_value)),
        )
        for kind, (bucket_market_value, bucket_cost) in kind_totals.items()
    ]

    pnl = total_market_value - total_cost
    result = PortfolioValuation(
        ok=True,
        currency="CNY",
        totals=PortfolioTotals(
            market_value=round_money(total_market_value),
            cost=round_money(total_cost),
            pnl=round_money(pnl),
            return_ratio=(
                round_percent(_ratio(pnl, total_cost)) if not is_near_zero(total_cost) else None
            ),
        ),
        positions=position_results,
        by_kind=kind_summaries,
    )
    return build_view(
        PortfolioValuationView,
        result,
        markdown=presenter.render_portfolio_valuation(result),
    )


# --------------------------------------------------------------------------- #
# index moving-average deviation
# --------------------------------------------------------------------------- #
def compute_ma_deviation(
    secids: Sequence[SecID],
    window: int = 500,
    tail: int = 3,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
) -> MADeviationView:
    """Read local Parquet and compute close vs moving-average deviation."""
    if window < 2:
        raise InvalidInputError("window must be >= 2")
    if tail < 1:
        raise InvalidInputError("tail must be >= 1")

    series: list[MADeviationSeries] = []
    for secid in secids:
        try:
            frame = load_local_frame(secid, period, adjust)
        except DatasetNotFoundError as exc:
            raise DatasetNotFoundError(
                f"{secid}：本地无数据，先调用 astock_data.sync_dataset"
            ) from exc
        rows_frame = (
            frame.lazy()
            .with_columns(pl.col("close").cast(pl.Float64).rolling_mean(window).alias("ma"))
            .filter(pl.col("ma").is_not_null())
            .tail(tail)
            .with_columns(
                pl.when(pl.col("ma").abs() > ZERO_EPS)
                .then(pl.col("close") / pl.col("ma") - 1.0)
                .otherwise(0.0)
                .alias("deviation")
            )
            .select(
                "timestamp",
                pl.col("close").cast(pl.Float64).round(2).alias("close"),
                pl.col("ma").round(2).alias("ma"),
                pl.col("deviation").round(4).alias("deviation"),
            )
            .collect()
        )
        rows: list[MADeviationPoint] = [
            MADeviationPoint(
                timestamp=parse_bar_timestamp(row["timestamp"]),
                close=float(row["close"]),
                ma=float(row["ma"]),
                deviation=float(row["deviation"]),
            )
            for row in rows_frame.iter_rows(named=True)
        ]
        if not rows:
            raise InvalidInputError(f"{secid}：不足 {window} 根，无法计算 MA{window}")
        series.append(
            MADeviationSeries(
                secid=secid,
                name=get_name(secid),
                points=rows,
            )
        )

    result = MADeviation(ok=True, window=window, series=series)
    return build_view(
        MADeviationView,
        result,
        markdown=presenter.render_ma_deviation(result),
    )


# --------------------------------------------------------------------------- #
# glide path (static prices)
# --------------------------------------------------------------------------- #
def compute_glide_path(current: list[ClassFlow], months: list[int] | None = None) -> GlidePathView:
    """Project class weights assuming static prices and fixed monthly flows."""
    selected_months = months if months is not None and len(months) > 0 else [0, 6, 12, 24, 30]
    month_points = sorted({0, *selected_months})
    if any(month < 0 for month in month_points):
        raise InvalidInputError("months must be >= 0")

    schedules: list[_FlowSchedule] = []
    for flow in current:
        name = flow.name.strip()
        if not name:
            raise InvalidInputError("each class needs a name")
        value = float(flow.value)
        monthly = float(flow.monthly)
        if value < 0:
            raise InvalidInputError(f"{name}: value must be >= 0")
        schedules.append(_FlowSchedule(name=name, value=value, monthly=monthly))

    base = sum((item.value for item in schedules), 0.0)
    flow_total = sum((item.monthly for item in schedules), 0.0)

    rows: list[GlidePathStep] = []
    for month in month_points:
        total = base + flow_total * month
        classes = [
            GlideClass(
                name=item.name,
                value=round_money(item.value + item.monthly * month),
                weight=(
                    round_percent(_ratio(item.value + item.monthly * month, total))
                    if not is_near_zero(total)
                    else 0.0
                ),
            )
            for item in schedules
        ]
        rows.append(GlidePathStep(month=month, total=round_money(total), classes=classes))

    result = GlidePath(ok=True, schedule=rows)
    return build_view(
        GlidePathView,
        result,
        markdown=presenter.render_glide_path(result),
    )


# --------------------------------------------------------------------------- #
# rebalance
# --------------------------------------------------------------------------- #
def compute_rebalance_plan(
    current: list[ClassFlow],
    targets: list[ClassTarget],
    band: float = 5e-2,
) -> RebalancePlanView:
    """Compare current weights with target weights and list trades outside the band."""
    if band < 0:
        raise InvalidInputError("band must be >= 0")
    if not targets:
        raise InvalidInputError("targets must not be empty")

    values: dict[str, float] = {}
    for flow in current:
        name = flow.name.strip()
        if not name:
            raise InvalidInputError("each current class needs a name")
        values[name] = float(flow.value)

    target_weights: dict[str, float] = {}
    for target in targets:
        name = target.name.strip()
        if not name:
            raise InvalidInputError("each target needs a name")
        if name in target_weights:
            raise InvalidInputError(f"duplicate target for {name!r}")
        target_weights[name] = float(target.target_weight)
        values.setdefault(name, 0.0)

    total = sum(values.values(), 0.0)
    if total <= ZERO_EPS:
        raise InvalidInputError("current values must sum to > 0 (sum of the classes' value fields)")

    target_sum = sum(target_weights.values(), 0.0)
    if abs(target_sum - 1.0) > 5e-3 + BOUNDARY_EPS:
        raise InvalidInputError(f"targets 应合计 1，当前 {float(target_sum):.4f}")

    band = float(band)
    rows: list[RebalancePosition] = []
    trades: list[RebalanceTrade] = []
    for name, value in values.items():
        target_weight = target_weights.get(name, 0.0)
        current_weight = _ratio(value, total)
        drift = current_weight - target_weight
        target_value = total * target_weight
        trade = target_value - value
        outside = abs(drift) > band + BOUNDARY_EPS
        action = TradeAction.HOLD
        if outside:
            action = TradeAction.BUY if trade > 0 else TradeAction.SELL
            trades.append(
                RebalanceTrade(
                    name=name,
                    action=action,
                    amount=round_money(abs(trade)),
                )
            )
        rows.append(
            RebalancePosition(
                name=name,
                current_value=round_money(value),
                current_weight=round_percent(current_weight),
                target_weight=round_percent(target_weight),
                drift=round_percent(drift),
                target_value=round_money(target_value),
                trade_amount=round_money(trade),
                action=action,
                outside_band=outside,
            )
        )

    result = RebalancePlan(
        ok=True,
        total=round_money(total),
        band=band,
        positions=rows,
        trades=trades,
    )
    return build_view(
        RebalancePlanView,
        result,
        markdown=presenter.render_rebalance_plan(result),
    )


# --------------------------------------------------------------------------- #
# cash-flow budget
# --------------------------------------------------------------------------- #
def compute_cashflow_plan(
    income: float,
    expense: float,
    buckets: list[Bucket],
) -> CashflowPlanView:
    """Split monthly surplus into buckets; one bucket may absorb the remainder."""
    surplus = income - expense
    if surplus < -ZERO_EPS:
        raise InvalidInputError("支出大于收入，结余为负")
    surplus = 0.0 if abs(surplus) <= ZERO_EPS else surplus

    balancing = [bucket for bucket in buckets if bucket.balancing]
    if len(balancing) > 1:
        raise InvalidInputError("只允许一个 balancing=True 的桶")
    if not buckets:
        raise InvalidInputError("buckets must not be empty")

    fixed = sum(
        (
            float(bucket.amount if bucket.amount is not None else 0.0)
            for bucket in buckets
            if not bucket.balancing
        ),
        0.0,
    )
    remainder = surplus - fixed

    rows: list[CashflowBucket] = []
    for bucket in buckets:
        name = bucket.name.strip()
        if not name:
            raise InvalidInputError("each bucket needs a name")
        amount = (
            remainder
            if bucket.balancing
            else float(bucket.amount if bucket.amount is not None else 0.0)
        )
        if amount < -ZERO_EPS:
            raise InvalidInputError(f"{name}: 金额为负，固定项合计 {fixed:.2f} 超过结余")
        amount = 0.0 if abs(amount) <= ZERO_EPS else amount
        rows.append(
            CashflowBucket(
                name=name,
                amount=round_money(amount),
                annual=round_money(amount * 12),
                share=round_percent(_ratio(amount, surplus)),
                balancing=bucket.balancing,
                note=bucket.note,
            )
        )

    allocated = sum((row.amount for row in rows), 0.0)
    result = CashflowPlan(
        ok=True,
        income=round_money(income),
        expense=round_money(expense),
        surplus=round_money(surplus),
        allocated=round_money(allocated),
        unallocated=round_money(surplus - allocated),
        buckets=rows,
    )
    return build_view(
        CashflowPlanView,
        result,
        markdown=presenter.render_cashflow_plan(result),
    )


# --------------------------------------------------------------------------- #
# triggers
# --------------------------------------------------------------------------- #
def check_triggers(items: list[TriggerRule]) -> TriggerCheckView:
    """Evaluate level rules against supplied closing values."""
    rows: list[TriggerCheckResult] = []
    for rule in items:
        name = rule.name.strip()
        if not name:
            raise InvalidInputError("each trigger needs a name")
        value = float(rule.value)
        level = float(rule.level)
        if level <= 0:
            raise InvalidInputError(f"{name}: level must be > 0")
        operator = TriggerOperator(rule.operator)
        if operator is TriggerOperator.BELOW:
            triggered = value < level - BOUNDARY_EPS
        elif operator is TriggerOperator.ABOVE:
            triggered = value > level + BOUNDARY_EPS
        elif operator is TriggerOperator.AT_OR_BELOW:
            triggered = value <= level + BOUNDARY_EPS
        else:
            triggered = value >= level - BOUNDARY_EPS
        rows.append(
            TriggerCheckResult(
                name=name,
                value=round_money(value),
                level=round_money(level),
                operator=operator,
                distance=round_percent(value / level - 1),
                triggered=triggered,
                action=rule.action,
            )
        )

    result = TriggerCheck(
        ok=True,
        checks=rows,
        triggered=[row.name for row in rows if row.triggered],
    )
    return build_view(
        TriggerCheckView,
        result,
        markdown=presenter.render_trigger_check(result),
    )


# --------------------------------------------------------------------------- #
# scheduled migration
# --------------------------------------------------------------------------- #
def compute_migration_plan(
    items: list[MigrationItem],
    dates: list[Date] | None = None,
    weights: list[float] | None = None,
) -> MigrationPlanView:
    """Split an exit into equal-weight (or custom) tranches."""
    if not items:
        raise InvalidInputError("items must not be empty")

    values: list[tuple[str, float]] = []
    for item in items:
        name = item.name.strip()
        if not name:
            raise InvalidInputError("each item needs a name")
        value = float(item.value)
        if value < 0:
            raise InvalidInputError(f"{name}: value must be >= 0")
        values.append((name, value))

    if weights is not None and len(weights) > 0:
        total_weight = sum((float(weight) for weight in weights), 0.0)
        if total_weight <= ZERO_EPS:
            raise InvalidInputError("weights must sum to > 0")
        normalized = [float(raw) / total_weight for raw in weights]
    else:
        normalized = [1.0 / 3.0] * 3

    batches = len(normalized)
    if dates is not None and len(dates) != batches:
        raise InvalidInputError("dates 数量必须与批次一致")

    remaining = {name: value for name, value in values}
    result_batches: list[MigrationBatch] = []
    for index, weight in enumerate(normalized):
        allocations: list[MigrationAllocation] = []
        total_sell = 0.0
        for name, value in values:
            sell = value * weight
            remaining[name] -= sell
            total_sell += sell
            allocations.append(
                MigrationAllocation(
                    name=name,
                    sell_amount=round_money(sell),
                    remaining=round_money(remaining[name]),
                )
            )
        result_batches.append(
            MigrationBatch(
                batch=index + 1,
                date=dates[index] if dates is not None else None,
                weight=round_percent(weight),
                allocations=allocations,
                total_sell=round_money(total_sell),
                total_remaining=round_money(sum(remaining.values(), 0.0)),
            )
        )

    result = MigrationPlan(ok=True, batches=result_batches)
    return build_view(
        MigrationPlanView,
        result,
        markdown=presenter.render_migration_plan(result),
    )
