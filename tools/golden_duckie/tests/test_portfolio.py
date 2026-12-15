"""Portfolio arithmetic: pure functions, so no fixtures beyond plain numbers."""

from datetime import date as Date
from typing import Any, cast

import pytest

from golden_duckie.portfolio import calc
from golden_duckie.portfolio.models import (
    AssetKind,
    Bucket,
    ClassFlow,
    ClassTarget,
    MigrationItem,
    Position,
    TriggerOperator,
    TriggerRule,
)


def test_value_portfolio_totals_and_weights() -> None:
    result = calc.calculate_valuation(
        [
            Position(
                name="紫金矿业",
                kind=AssetKind.STOCK,
                quantity=1000,
                price=18.2,
                cost_per_unit=15.0,
            ),
            Position(name="沪深300ETF", kind=AssetKind.FUND, quantity=20000, price=4.1),
        ],
        cash=5000.0,
    )
    assert result.totals.market_value == 18200.0 + 82000.0 + 5000.0
    assert sum(item.weight for item in result.positions) == pytest.approx(1.0)
    assert result.by_kind[0].label


def test_rebalance_plan_flags_out_of_band_classes() -> None:
    result = calc.compute_rebalance_plan(
        [ClassFlow(name="gold", value=4000.0), ClassFlow(name="equity", value=6000.0)],
        [
            ClassTarget(name="gold", target_weight=0.20),
            ClassTarget(name="equity", target_weight=0.80),
        ],
        band=5e-2,
    )
    actions = {row.name: row.action.value for row in result.positions}
    assert actions == {"gold": "sell", "equity": "buy"}


def test_cashflow_plan_balancing_bucket_absorbs_remainder() -> None:
    result = calc.compute_cashflow_plan(
        23000.0,
        8000.0,
        [
            Bucket(name="living", amount=6000.0),
            Bucket(name="invest", balancing=True),
        ],
    )
    assert result.surplus == 15000.0
    assert result.unallocated == 0.0


def test_check_triggers_reports_distance() -> None:
    result = calc.check_triggers(
        [
            TriggerRule(
                name="gold", value=95.0, level=100.0, operator=TriggerOperator.BELOW, action="buy"
            ),
            TriggerRule(
                name="equity",
                value=110.0,
                level=100.0,
                operator=TriggerOperator.ABOVE,
                action="trim",
            ),
        ]
    )
    fired = {row.name: row.triggered for row in result.checks}
    assert fired == {"gold": True, "equity": True}


def test_domain_accepts_plain_strings_for_enums() -> None:
    """Direct Python callers may pass "stock"/"below"; the domain coerces."""
    result = calc.calculate_valuation(
        [Position(name="cash-like", kind=cast(Any, "cash"), quantity=1, price=100.0)]
    )
    assert result.by_kind[0].kind is AssetKind.CASH

    fired = calc.check_triggers(
        [
            TriggerRule(
                name="gold",
                value=95.0,
                level=100.0,
                # a raw string on purpose: the domain coerces it
                operator=cast(Any, "below"),
                action="buy",
            )
        ]
    )
    assert fired.checks[0].operator is TriggerOperator.BELOW


def test_migration_plan_splits_equal_thirds() -> None:
    result = calc.compute_migration_plan(
        [MigrationItem(name="gold", value=300.0)],
        dates=[Date(2026, 1, 5), Date(2026, 2, 2), Date(2026, 3, 2)],
    )
    assert [batch.total_sell for batch in result.batches] == [100.0, 100.0, 100.0]
    assert result.batches[-1].total_remaining == 0.0
