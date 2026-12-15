"""Ledger integrity verification."""

import json
from datetime import date as Date
from datetime import datetime as DateTime
from pathlib import Path

import polars as pl

from golden_duckie.core.rounding import BOUNDARY_EPS, ZERO_EPS
from golden_duckie.core.views import build_view
from golden_duckie.portfolio.models import LedgerVerification
from golden_duckie.portfolio.presenters import ledger as presenter
from golden_duckie.portfolio.presenters.responses import LedgerVerificationView

from .codec import _row_key, _row_key_expr
from .common import (
    _ALLOWED_RECONCILIATION_STATUSES,
    _ALLOWED_TXN_TYPES,
    _RECONCILIATION_SCHEMA,
    _SCHEMA_VERSION,
    _SNAPSHOT_SCHEMA,
    _TRANSACTION_SCHEMA,
)
from .store import (
    _empty_frame,
    _get_root,
    _manifest_path,
    _read_table,
    _reconciliations_path,
    _sha256,
    _snapshots_path,
    _transactions_path,
)


def _replay_as_of(
    transactions: pl.DataFrame,
    as_of: Date,
    known_at: DateTime,
) -> tuple[dict[str, float], dict[str, float]]:
    """Replay holding quantities and cash buckets known at snapshot time."""
    if not transactions.height:
        return {}, {}
    known = transactions.lazy().filter(pl.col("recorded_at") <= known_at)
    superseded_ids = [
        str(value)
        for value in known.select(pl.col("supersedes_id").drop_nulls().unique())
        .collect()["supersedes_id"]
        .to_list()
    ]
    if superseded_ids:
        known = known.filter(~pl.col("txn_id").is_in(superseded_ids))
    filtered = known.filter(pl.col("date") <= as_of)
    delta_expr = (
        pl.when(pl.col("type").is_in(["opening", "buy", "subscribe", "dividend"]))
        .then(pl.col("quantity").fill_null(0.0))
        .when(pl.col("type").is_in(["sell", "redeem"]))
        .then(-pl.col("quantity").fill_null(0.0))
        .otherwise(0.0)
    )
    qty_rows = (
        filtered.with_columns(delta_expr.alias("_delta"))
        .filter(
            pl.col("instrument_id").is_not_null()
            & (pl.col("instrument_id") != "")
            & (pl.col("category") != "现金")
            & (pl.col("_delta") != 0.0)
        )
        .with_columns((pl.col("category") + pl.lit(":") + pl.col("instrument_id")).alias("_key"))
        .group_by("_key")
        .agg(pl.col("_delta").sum().alias("_value"))
        .collect()
    )
    quantities: dict[str, float] = {
        str(key): float(value)
        for key, value in zip(qty_rows["_key"].to_list(), qty_rows["_value"].to_list(), strict=True)
    }
    cash_rows = (
        filtered.filter(
            pl.col("bucket").is_not_null()
            & (pl.col("bucket") != "")
            & pl.col("amount").is_not_null()
        )
        .with_columns((pl.lit("现金:bucket:") + pl.col("bucket")).alias("_key"))
        .group_by("_key")
        .agg(pl.col("amount").sum().alias("_value"))
        .collect()
    )
    cash: dict[str, float] = {
        str(key): float(value)
        for key, value in zip(
            cash_rows["_key"].to_list(), cash_rows["_value"].to_list(), strict=True
        )
    }
    return quantities, cash


def _load_ledger_frames(
    root: Path, errors: list[str]
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    transactions = _empty_frame(_TRANSACTION_SCHEMA)
    snapshots = _empty_frame(_SNAPSHOT_SCHEMA)
    reconciliations = _empty_frame(_RECONCILIATION_SCHEMA)
    txn_path = _transactions_path(root)
    snap_path = _snapshots_path(root)
    reconciliation_path = _reconciliations_path(root)
    if txn_path.exists():
        try:
            transactions = _read_table(txn_path, _TRANSACTION_SCHEMA)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    if snap_path.exists():
        try:
            snapshots = _read_table(snap_path, _SNAPSHOT_SCHEMA)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    if reconciliation_path.exists():
        try:
            reconciliations = _read_table(reconciliation_path, _RECONCILIATION_SCHEMA)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    return transactions, snapshots, reconciliations


def _validate_transactions(transactions: pl.DataFrame, errors: list[str]) -> None:
    if not transactions.height:
        return
    if transactions.height:
        num_unique_rows = (
            transactions.lazy()
            .select(
                pl.col("txn_id").n_unique().alias("num_unique"),
                pl.len().alias("num_rows"),
            )
            .collect()
            .row(0, named=True)
        )
        if num_unique_rows["num_unique"] != num_unique_rows["num_rows"]:
            errors.append("transactions 存在重复 txn_id")
        invalid_types = (
            transactions.lazy()
            .filter(~pl.col("type").is_in(list(_ALLOWED_TXN_TYPES)))
            .select("txn_id", "type")
            .collect()
        )
        for row in invalid_types.iter_rows(named=True):
            errors.append(f"transaction {row['txn_id']} type 非法：{row['type']}")
        supersedes = transactions.lazy().filter(pl.col("supersedes_id").is_not_null())
        num_target_stats = (
            supersedes.select(
                pl.len().alias("num_rows"),
                pl.col("supersedes_id").n_unique().alias("num_unique"),
            )
            .collect()
            .row(0, named=True)
        )
        if num_target_stats["num_unique"] != num_target_stats["num_rows"]:
            errors.append("有多条交易更正同一 txn_id")
        self_targets = (
            supersedes.filter(pl.col("supersedes_id") == pl.col("txn_id"))
            .select("txn_id")
            .collect()
        )
        for row in self_targets.iter_rows(named=True):
            errors.append(f"{row['txn_id']} 不能自我更正")
        missing_targets = (
            supersedes.select(
                pl.col("txn_id"),
                pl.col("supersedes_id").alias("target"),
            )
            .filter(pl.col("target") != pl.col("txn_id"))
            .join(
                transactions.lazy().select(pl.col("txn_id").alias("existing_id")),
                left_on="target",
                right_on="existing_id",
                how="anti",
            )
            .collect()
        )
        for row in missing_targets.iter_rows(named=True):
            errors.append(f"{row['txn_id']} 更正了不存在的交易 {row['target']}")


def _validate_reconciliations(reconciliations: pl.DataFrame, errors: list[str]) -> None:
    if not reconciliations.height:
        return
    if reconciliations.height:
        reconciliation_ids = reconciliations["reconciliation_id"].to_list()
        if len(set(reconciliation_ids)) != len(reconciliation_ids):
            errors.append("reconciliations 存在重复 reconciliation_id")
        invalid_statuses = (
            reconciliations.lazy()
            .filter(~pl.col("status").is_in(list(_ALLOWED_RECONCILIATION_STATUSES)))
            .select("reconciliation_id", "status")
            .collect()
        )
        for row in invalid_statuses.iter_rows(named=True):
            errors.append(f"reconciliation {row['reconciliation_id']} status 非法：{row['status']}")
        empty_notes = (
            reconciliations.lazy()
            .filter(pl.col("note").is_null() | (pl.col("note").str.strip_chars() == ""))
            .select("reconciliation_id")
            .collect()
        )
        for row in empty_notes.iter_rows(named=True):
            errors.append(f"reconciliation {row['reconciliation_id']} note 为空")
        missing_dates = (
            reconciliations.lazy()
            .filter(pl.col("as_of").is_null())
            .select("reconciliation_id")
            .collect()
        )
        for row in missing_dates.iter_rows(named=True):
            errors.append(f"reconciliation {row['reconciliation_id']} as_of 为空")


def _validate_snapshots(
    snapshots: pl.DataFrame, transactions: pl.DataFrame, errors: list[str]
) -> None:
    if not snapshots.height:
        return
    if snapshots.height:
        snapshot_ids = (
            snapshots.lazy()
            .select("snapshot_id")
            .unique()
            .sort("snapshot_id")
            .collect()["snapshot_id"]
            .to_list()
        )
        for snapshot_id in snapshot_ids:
            frame = snapshots.lazy().filter(pl.col("snapshot_id") == snapshot_id).collect()
            as_of = frame["as_of"][0]
            if frame.lazy().select(pl.col("as_of").n_unique()).collect().item() != 1:
                errors.append(f"快照 {snapshot_id} 的 as_of 不一致")
            known_raw = frame.lazy().select(pl.col("recorded_at").max()).collect().item()
            if not isinstance(known_raw, DateTime):
                errors.append(f"快照 {snapshot_id} 缺少 recorded_at")
                continue
            known_at = known_raw
            num_key_stats = (
                frame.lazy()
                .select(_row_key_expr().alias("_key"))
                .select(
                    pl.col("_key").n_unique().alias("num_unique"),
                    pl.len().alias("num_rows"),
                )
                .collect()
                .row(0, named=True)
            )
            if num_key_stats["num_unique"] != num_key_stats["num_rows"]:
                errors.append(f"快照 {snapshot_id} 存在重复持仓行")
            weight_sum = frame.lazy().select(pl.col("weight").sum()).collect().item() or 0.0
            if abs(float(weight_sum) - 1.0) > 5e-4 + BOUNDARY_EPS:
                errors.append(f"快照 {snapshot_id} 权重合计 {weight_sum:.6f} != 1")
            total_mv = frame.lazy().select(pl.col("market_value").sum()).collect().item() or 0.0
            if float(total_mv) <= ZERO_EPS:
                errors.append(f"快照 {snapshot_id} 总市值为 0")
            bad_prices = (
                frame.lazy()
                .filter(pl.col("quantity").is_not_null() & pl.col("price").is_not_null())
                .with_columns((pl.col("quantity") * pl.col("price")).round(2).alias("_computed"))
                .with_columns(
                    pl.max_horizontal(pl.lit(5e-2), (pl.col("_computed") * 1e-4).round(2)).alias(
                        "_tolerance"
                    )
                )
                .filter(
                    (pl.col("market_value") - pl.col("_computed")).abs()
                    > pl.col("_tolerance") + BOUNDARY_EPS
                )
                .select("name")
                .collect()
            )
            for row in bad_prices.iter_rows(named=True):
                errors.append(f"快照 {snapshot_id} {row['name']} 市值 != 数量×价格")
            expected_weight = (pl.col("market_value") / pl.lit(float(total_mv))).round(6)
            bad_weights = (
                frame.lazy()
                .filter((pl.col("weight") - expected_weight).abs() > 1e-4 + BOUNDARY_EPS)
                .select("name")
                .collect()
            )
            for row in bad_weights.iter_rows(named=True):
                errors.append(f"快照 {snapshot_id} {row['name']} 权重与市值不符")
            quantities, cash = _replay_as_of(transactions, as_of, known_at)
            for row in frame.iter_rows(named=True):
                key = _row_key(row["category"], row["instrument_id"], row["bucket"], row["name"])
                if row["category"] == "现金" and not row["instrument_id"]:
                    expected = cash.get(f"现金:bucket:{row['bucket'] or row['name']}", 0.0)
                    actual = float(row["market_value"])
                    if abs(actual - expected) > 1e-2 + BOUNDARY_EPS:
                        errors.append(
                            f"快照 {snapshot_id} 现金 {row['bucket'] or row['name']} "
                            f"市值 {actual:.2f} != 事件重放 {expected:.2f}"
                        )
                elif row["instrument_id"]:
                    expected_qty = quantities.get(key, 0.0)
                    quantity_value = row["quantity"]
                    actual_qty = float(quantity_value) if quantity_value is not None else 0.0
                    if abs(actual_qty - expected_qty) > 1e-4 + BOUNDARY_EPS:
                        errors.append(
                            f"快照 {snapshot_id} {row['name']} 数量 {actual_qty:.4f} "
                            f"!= 事件重放 {expected_qty:.4f}"
                        )


def _validate_manifest(root: Path, errors: list[str]) -> None:
    txn_path = _transactions_path(root)
    snap_path = _snapshots_path(root)
    reconciliation_path = _reconciliations_path(root)
    manifest_path = _manifest_path(root)
    if not manifest_path.exists():
        errors.append(f"缺少文件：{manifest_path}")
    else:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("schema_version") != _SCHEMA_VERSION:
                errors.append(f"manifest schema_version != {_SCHEMA_VERSION}")
            tables = manifest.get("tables", {})
            paths = {
                "transactions": txn_path,
                "snapshots": snap_path,
                "reconciliations": reconciliation_path,
            }
            if not tables:
                errors.append("manifest 没有登记任何表")
            for name, info in tables.items():
                path = paths.get(name)
                if path is None:
                    errors.append(f"manifest 含未知表 {name}")
                    continue
                if not path.exists():
                    errors.append(f"manifest 登记的表文件不存在：{path.name}")
                    continue
                if info.get("rows") != (pl.scan_parquet(path).select(pl.len()).collect().item()):
                    errors.append(f"manifest {name} 行数不一致")
                if info.get("sha256") != _sha256(path):
                    errors.append(f"manifest {name} 哈希不一致")
            for name, path in paths.items():
                if path.exists() and name not in tables:
                    errors.append(f"manifest 缺少表 {name}")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"manifest 校验失败：{exc}")


def verify_integrity(ledger_dir: Path | None = None) -> LedgerVerificationView:
    """Validate schemas, duplicates, correction links, arithmetic and replay."""
    root = _get_root(ledger_dir)
    errors: list[str] = []
    warnings: list[str] = []
    transactions, snapshots, reconciliations = _load_ledger_frames(root, errors)
    _validate_transactions(transactions, errors)
    _validate_reconciliations(reconciliations, errors)
    _validate_snapshots(snapshots, transactions, errors)
    _validate_manifest(root, errors)
    checks_passed = not errors
    result = LedgerVerification(
        ok=True,
        checks_passed=checks_passed,
        num_transactions=transactions.height,
        num_snapshots=snapshots.height,
        num_reconciliations=reconciliations.height,
        errors=errors,
        warnings=warnings,
    )
    return build_view(
        LedgerVerificationView,
        result,
        markdown=presenter.render_ledger_verification(result),
    )
