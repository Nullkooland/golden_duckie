"""Append-only Parquet ledger: transactions, snapshots, replay verify."""

from datetime import date as Date
from pathlib import Path
from typing import Any, cast

import polars as pl
import pytest

from golden_duckie.portfolio import ledger
from golden_duckie.portfolio.ledger.store import _read_reconciliations, _read_transactions
from golden_duckie.portfolio.models import (
    LedgerSnapshotPositionInput,
    LedgerTable,
    LedgerTransactionInput,
    LedgerTransactionType,
    ReconciliationStatus,
)


def _opening_rows() -> list[LedgerTransactionInput]:
    return [
        LedgerTransactionInput(
            date=Date(2026, 12, 16),
            type=LedgerTransactionType.OPENING,
            category="黄金",
            name="黄金积存金",
            instrument_id="118.SHAU",
            quantity=217.5,
            price=917.33,
            total_cost=199519.28,
            source="doc_backfill",
        ),
        LedgerTransactionInput(
            date=Date(2026, 12, 16),
            type=LedgerTransactionType.OPENING,
            category="现金",
            name="应急金",
            bucket="应急金",
            amount=21000.0,
            source="doc_backfill",
        ),
    ]


def test_append_transactions_and_duplicates(tmp_path: Path) -> None:
    result = ledger.append_transactions(_opening_rows(), tmp_path)
    assert result.num_rows_added == 2
    assert result.num_rows == 2

    with pytest.raises(ValueError, match="duplicate transaction"):
        ledger.append_transactions(_opening_rows(), tmp_path)

    frame = _read_transactions(tmp_path)
    assert frame.height == 2
    assert frame.schema["quantity"] == pl.Float64
    assert frame.schema["amount"] == pl.Float64
    assert isinstance(frame.schema["type"], pl.Enum)
    assert isinstance(frame.schema["category"], pl.Categorical)
    recorded_dtype = frame.schema["recorded_at"]
    assert isinstance(recorded_dtype, pl.Datetime)
    assert recorded_dtype.time_zone is None


def test_correction_supersedes_existing_row(tmp_path: Path) -> None:
    ledger.append_transactions(_opening_rows(), tmp_path)
    opening = _read_transactions(tmp_path).filter(pl.col("category") == "黄金")
    original_id = opening["txn_id"][0]
    correction = LedgerTransactionInput(
        date=Date(2026, 12, 16),
        type=LedgerTransactionType.OPENING,
        category="黄金",
        name="黄金积存金",
        instrument_id="118.SHAU",
        quantity=217.5,
        price=917.33,
        total_cost=199519.00,
        source="correction",
        note="corrected cost",
        supersedes_id=original_id,
    )
    ledger.append_transactions([correction], tmp_path)
    frame = _read_transactions(tmp_path)
    assert frame.filter(pl.col("supersedes_id") == original_id).height == 1

    # A snapshot taken after the correction must replay only the active row.
    ledger.append_snapshot(
        "snap-corrected",
        Date(2026, 12, 16),
        [
            LedgerSnapshotPositionInput(
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=217.5,
                price=795.88,
                cost=199519.0,
                price_source="sge",
            ),
            LedgerSnapshotPositionInput(
                category="现金",
                name="应急金",
                bucket="应急金",
                market_value=21000.0,
                cost=21000.0,
                price_source="document",
            ),
        ],
        ledger_dir=tmp_path,
    )
    verify = ledger.verify_integrity(tmp_path)
    assert verify.checks_passed is True


def test_snapshot_weights_and_replay_verify(tmp_path: Path) -> None:
    ledger.append_transactions(_opening_rows(), tmp_path)
    ledger.append_snapshot(
        "snap-1",
        Date(2026, 12, 16),
        [
            LedgerSnapshotPositionInput(
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=217.5,
                price=795.88,
                cost=199519.28,
                price_source="sge",
            ),
            LedgerSnapshotPositionInput(
                category="现金",
                name="应急金",
                bucket="应急金",
                market_value=21000.0,
                cost=21000.0,
                price_source="document",
            ),
        ],
        document_hash="abc",
        ledger_dir=tmp_path,
    )
    snapshot = ledger.get_snapshot(tmp_path)
    from golden_duckie.portfolio.models import LedgerSnapshotData

    assert isinstance(snapshot.state, LedgerSnapshotData)
    state = snapshot.state
    assert state.total_market_value == 173103.9 + 21000.0
    assert state.positions[0].weight + state.positions[1].weight == pytest.approx(1.0)
    assert ledger.verify_integrity(tmp_path).checks_passed is True

    with pytest.raises(ValueError, match="already exists"):
        ledger.append_snapshot(
            "snap-1",
            Date(2026, 12, 16),
            [
                LedgerSnapshotPositionInput(
                    category="现金", name="应急金", bucket="应急金", market_value=1.0
                )
            ],
            ledger_dir=tmp_path,
        )


def test_snapshot_quantity_mismatch_fails_verify(tmp_path: Path) -> None:
    ledger.append_transactions(_opening_rows(), tmp_path)
    # Deliberately snapshot a quantity that does not match the opening row.
    ledger.append_snapshot(
        "bad-quality",
        Date(2026, 12, 16),
        [
            LedgerSnapshotPositionInput(
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=100.0,
                price=795.88,
                cost=79588.0,
                price_source="sge",
            ),
        ],
        ledger_dir=tmp_path,
    )
    verify = ledger.verify_integrity(tmp_path)
    assert verify.checks_passed is False
    assert any("事件重放" in error for error in verify.errors)


def test_snapshot_arithmetic_rejects_mismatch(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="market_value"):
        ledger.append_snapshot(
            "bad-math",
            Date(2026, 12, 16),
            [
                LedgerSnapshotPositionInput(
                    category="黄金",
                    name="黄金积存金",
                    instrument_id="118.SHAU",
                    quantity=10.0,
                    price=100.0,
                    market_value=999.0,
                )
            ],
            ledger_dir=tmp_path,
        )


def test_bitemporal_replay_keeps_old_snapshot_valid(tmp_path: Path) -> None:
    ledger.append_transactions(_opening_rows(), tmp_path)
    ledger.append_snapshot(
        "snap-day1",
        Date(2026, 12, 16),
        [
            LedgerSnapshotPositionInput(
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=217.5,
                price=795.88,
                cost=199519.28,
                price_source="sge",
            ),
            LedgerSnapshotPositionInput(
                category="现金",
                name="应急金",
                bucket="应急金",
                market_value=21000.0,
                cost=21000.0,
                price_source="document",
            ),
        ],
        ledger_dir=tmp_path,
    )
    # Later buy transaction + later snapshot; old snapshot was recorded before it.
    ledger.append_transactions(
        [
            LedgerTransactionInput(
                date=Date(2026, 12, 17),
                type=LedgerTransactionType.BUY,
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=10.0,
                price=800.0,
                amount=-8000.0,
                bucket="应急金",
                source="app_confirm",
            )
        ],
        tmp_path,
    )
    # Old snapshot stays valid because replay is filtered to facts known at capture.
    assert ledger.verify_integrity(tmp_path).checks_passed is True


def test_realized_pnl_baseline_and_report(tmp_path: Path) -> None:
    ledger.append_transactions(
        [
            LedgerTransactionInput(
                date=Date(2026, 12, 31),
                type=LedgerTransactionType.OPENING,
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=10.0,
                price=100.0,
                total_cost=1000.0,
                source="doc_backfill",
            ),
            LedgerTransactionInput(
                date=Date(2026, 12, 31),
                type=LedgerTransactionType.OPENING,
                category="现金",
                name="应急金",
                bucket="应急金",
                amount=1000.0,
                source="doc_backfill",
            ),
            LedgerTransactionInput(
                date=Date(2026, 12, 31),
                type=LedgerTransactionType.REALIZED_PNL,
                category="已实现盈亏",
                name="期初已实现盈亏",
                amount=-200.0,
                source="doc_backfill",
            ),
        ],
        tmp_path,
    )
    ledger.append_snapshot(
        "2026-12-31-baseline",
        Date(2026, 12, 31),
        [
            LedgerSnapshotPositionInput(
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=10.0,
                price=100.0,
                cost=1000.0,
            ),
            LedgerSnapshotPositionInput(
                category="现金",
                name="应急金",
                bucket="应急金",
                market_value=1000.0,
                cost=1000.0,
            ),
        ],
        ledger_dir=tmp_path,
    )
    ledger.append_snapshot(
        "2027-01-02",
        Date(2027, 1, 2),
        [
            LedgerSnapshotPositionInput(
                category="黄金",
                name="黄金积存金",
                instrument_id="118.SHAU",
                quantity=10.0,
                price=110.0,
                cost=1000.0,
            ),
            LedgerSnapshotPositionInput(
                category="现金",
                name="应急金",
                bucket="应急金",
                market_value=1000.0,
                cost=1000.0,
            ),
        ],
        ledger_dir=tmp_path,
    )
    report = ledger.get_history_report(tmp_path)
    assert report.summary.baseline_realized == -200.0
    assert report.summary.realized_total == -200.0
    assert report.summary.unrealized == 100.0
    assert len(report.snapshots) == 2
    assert ledger.verify_integrity(tmp_path).checks_passed is True


def test_manual_reconciliation_and_backup(tmp_path: Path) -> None:
    ledger.append_transactions(_opening_rows(), tmp_path)
    result = ledger.record_manual_reconciliation(
        as_of=Date(2026, 12, 31),
        status=ReconciliationStatus.OK,
        note="App 总资产/份额/现金核对一致",
        source="manual",
        ledger_dir=tmp_path,
    )
    assert result.table is LedgerTable.RECONCILIATIONS
    reconciliations = _read_reconciliations(tmp_path)
    assert isinstance(reconciliations.schema["status"], pl.Enum)
    assert isinstance(reconciliations.schema["source"], pl.Categorical)
    verify = ledger.verify_integrity(tmp_path)
    assert verify.num_reconciliations == 1
    assert verify.checks_passed is True

    with pytest.raises(ValueError, match="duplicate reconciliation"):
        ledger.record_manual_reconciliation(
            as_of=Date(2026, 12, 31),
            status=ReconciliationStatus.OK,
            note="App 总资产/份额/现金核对一致",
            ledger_dir=tmp_path,
        )
    with pytest.raises(ValueError, match="unsupported reconciliation status"):
        ledger.record_manual_reconciliation(
            as_of=Date(2026, 12, 31),
            status=cast(Any, "weird"),
            note="x",
            ledger_dir=tmp_path,
        )

    backup_dir = tmp_path / "backups"
    backup = ledger.backup_files(backup_dir, tmp_path)
    assert Path("transactions.parquet") in backup.files
    assert Path("reconciliations.parquet") in backup.files
    assert backup.path.is_dir()


def test_build_baseline_from_document(tmp_path: Path) -> None:
    from golden_duckie.portfolio import baseline

    markdown = """---
data_as_of: "2026-12-31 收盘"
---

**已实现亏损 `-200.00`**

| 类别 | 市值 | 占比 |
| --- | --- | --- |
| 应急金 | `1,000.00` | `25.00%` |
| 个股弹药库 | `500.00` | `12.50%` |
| 黄金 | `2,000.00` | `50.00%` |
| 基金（宽基 + 主题） | `500.00` | `12.50%` |
| 合计 | `4,000.00` | `100.00%` |

### 黄金

| 持有/克 | 现价/克 | 成本/克 | 总市值 | 总成本 | 收益 | 收益率 |
| --- | --- | --- | --- | --- | --- | --- |
| `10` | `200.00` | `180.00` | `2,000.00` | `1,800.00` | `200.00` | `11.11%` |

### 基金

| 总市值 | 总成本 | 收益 | 收益率 |
| --- | --- | --- | --- |
| `500.00` | `600.00` | `-100.00` | `-16.67%` |

| 基金 | 份额 | 净值 | 市值 | 成本 | 收益 | 收益率 |
| --- | --- | --- | --- | --- | --- | --- |
| 沪深300 `150.000961` | `250.00` | `2.00` | `500.00` | `600.00` | `-100.00` | `-16.67%` |
"""
    result = baseline.build_from_document(markdown, as_of=Date(2026, 12, 31), ledger_dir=tmp_path)
    assert result.num_rows_snapshot == 4
    assert result.realized_pnl == -200.0
    assert ledger.verify_integrity(tmp_path).checks_passed is True
