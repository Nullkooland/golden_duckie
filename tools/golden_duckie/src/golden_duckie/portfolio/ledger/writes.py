"""Ledger append operations."""

from datetime import date as Date
from pathlib import Path

import polars as pl

from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.rounding import round_money
from golden_duckie.core.views import build_view
from golden_duckie.portfolio.models import (
    LedgerAppendSummary,
    LedgerSnapshotPositionInput,
    LedgerTable,
    LedgerTransactionInput,
    ReconciliationStatus,
)
from golden_duckie.portfolio.presenters import ledger as presenter
from golden_duckie.portfolio.presenters.responses import LedgerAppendSummaryView

from .codec import (
    _canonical_reconciliation_id,
    _normalize_snapshot_positions,
    _normalize_transaction,
    _now,
)
from .common import (
    _ALLOWED_RECONCILIATION_STATUSES,
    _RECONCILIATION_SCHEMA,
    _SNAPSHOT_SCHEMA,
    _TRANSACTION_SCHEMA,
)
from .store import (
    _atomic_write_parquet,
    _ensure_manifest_schema,
    _get_root,
    _ledger_lock,
    _read_table,
    _reconciliations_path,
    _snapshots_path,
    _transactions_path,
    _write_manifest_locked,
)


def append_transactions(
    items: list[LedgerTransactionInput],
    ledger_dir: Path | None = None,
) -> LedgerAppendSummaryView:
    """Validate and append transaction facts; duplicate IDs are rejected."""
    if not items:
        raise InvalidInputError("no transactions supplied")
    root = _get_root(ledger_dir)
    with _ledger_lock(root):
        return _append_transactions_locked(items, root)


def _append_transactions_locked(
    items: list[LedgerTransactionInput],
    root: Path,
) -> LedgerAppendSummaryView:
    _ensure_manifest_schema(root)
    path = _transactions_path(root)
    existing = _read_table(path, _TRANSACTION_SCHEMA)
    recorded_at = _now()
    records = [_normalize_transaction(item, recorded_at) for item in items]
    new_frame = pl.DataFrame(records, schema=_TRANSACTION_SCHEMA)

    existing_ids = set(existing["txn_id"].to_list()) if existing.height else set()
    new_ids = new_frame["txn_id"].to_list()
    if len(set(new_ids)) != len(new_ids):
        raise InvalidInputError("duplicate txn_id within the supplied batch")
    duplicates = existing_ids.intersection(new_ids)
    if duplicates:
        raise InvalidInputError(f"duplicate transaction already exists: {sorted(duplicates)[:3]}")

    all_ids = existing_ids.union(new_ids)
    superseded_targets = (
        set(existing["supersedes_id"].drop_nulls().to_list()) if existing.height else set()
    )
    superseded_targets |= set(new_frame["supersedes_id"].drop_nulls().to_list())
    for record in records:
        target = record["supersedes_id"]
        if target is None:
            continue
        if target not in all_ids:
            raise InvalidInputError(f"supersedes_id not found: {target}")
        if target == record["txn_id"]:
            raise InvalidInputError("transaction cannot supersede itself")
    # A single target may only be superseded once.
    targets = [record["supersedes_id"] for record in records if record["supersedes_id"] is not None]
    existing_superseded = (
        set(existing["supersedes_id"].drop_nulls().to_list()) if existing.height else set()
    )
    for target in targets:
        if target in existing_superseded:
            raise InvalidInputError(f"transaction already superseded: {target}")
    if len(set(targets)) != len(targets):
        raise InvalidInputError("multiple rows supersede the same transaction")
    _ = superseded_targets

    combined = pl.concat([existing, new_frame], how="vertical") if existing.height else new_frame
    _atomic_write_parquet(combined, path)
    _write_manifest_locked(root)
    result = LedgerAppendSummary(
        ok=True,
        table=LedgerTable.TRANSACTIONS,
        num_rows_added=new_frame.height,
        num_rows_skipped=0,
        num_rows=combined.height,
        path=path,
    )
    return build_view(
        LedgerAppendSummaryView,
        result,
        markdown=presenter.render_ledger_append_summary(result),
    )


def append_snapshot(
    snapshot_id: str,
    as_of: Date,
    positions: list[LedgerSnapshotPositionInput],
    document_hash: str = "",
    ledger_dir: Path | None = None,
) -> LedgerAppendSummaryView:
    """Append one dated valuation snapshot; existing snapshot_id is rejected."""
    root = _get_root(ledger_dir)
    with _ledger_lock(root):
        return _append_snapshot_locked(snapshot_id, as_of, positions, document_hash, root)


def _append_snapshot_locked(
    snapshot_id: str,
    as_of: Date,
    positions: list[LedgerSnapshotPositionInput],
    document_hash: str,
    root: Path,
) -> LedgerAppendSummaryView:
    _ensure_manifest_schema(root)
    path = _snapshots_path(root)
    existing = _read_table(path, _SNAPSHOT_SCHEMA)
    snapshot_id = snapshot_id.strip()
    existing_ids = set(existing["snapshot_id"].to_list()) if existing.height else set()
    if snapshot_id in existing_ids:
        raise InvalidInputError(f"snapshot_id already exists: {snapshot_id}")
    records = _normalize_snapshot_positions(positions, snapshot_id, as_of, document_hash, _now())
    new_frame = pl.DataFrame(records, schema=_SNAPSHOT_SCHEMA)
    combined = pl.concat([existing, new_frame], how="vertical") if existing.height else new_frame
    _atomic_write_parquet(combined, path)
    _write_manifest_locked(root)
    total = new_frame.lazy().select(pl.col("market_value").sum()).collect().item()
    total_amount = round_money(float(total)) if total is not None else 0.0
    result = LedgerAppendSummary(
        ok=True,
        table=LedgerTable.SNAPSHOTS,
        num_rows_added=new_frame.height,
        num_rows_skipped=0,
        num_rows=combined.height,
        path=path,
    )
    return build_view(
        LedgerAppendSummaryView,
        result,
        markdown=presenter.render_ledger_append_summary(
            result,
            snapshot_id=snapshot_id,
            as_of=as_of,
            total_market_value=total_amount,
        ),
    )


def record_manual_reconciliation(
    as_of: Date,
    status: ReconciliationStatus,
    note: str,
    source: str = "manual",
    ledger_dir: Path | None = None,
) -> LedgerAppendSummaryView:
    """Record one manual App/broker check status (ok/diff) as an audit trail."""
    root = _get_root(ledger_dir)
    with _ledger_lock(root):
        return _append_reconciliation_locked(as_of, status, note, source, root)


def _append_reconciliation_locked(
    as_of: Date,
    status: ReconciliationStatus,
    note: str,
    source: str,
    root: Path,
) -> LedgerAppendSummaryView:
    _ensure_manifest_schema(root)
    raw_status = status.strip().lower()
    if raw_status not in _ALLOWED_RECONCILIATION_STATUSES:
        raise InvalidInputError(
            f"unsupported reconciliation status: {status!r} "
            f"(expected {sorted(_ALLOWED_RECONCILIATION_STATUSES)})"
        )
    normalized_status = ReconciliationStatus(raw_status)
    normalized_source = source.strip() or "manual"
    normalized_note = note.strip()
    if not normalized_note:
        raise InvalidInputError("reconciliation note must not be empty")
    path = _reconciliations_path(root)
    existing = _read_table(path, _RECONCILIATION_SCHEMA)
    record = {
        "reconciliation_id": _canonical_reconciliation_id(
            as_of, normalized_source, normalized_status, normalized_note
        ),
        "as_of": as_of,
        "source": normalized_source,
        "status": normalized_status,
        "note": normalized_note,
        "recorded_at": _now(),
    }
    existing_ids = set(existing["reconciliation_id"].to_list()) if existing.height else set()
    if record["reconciliation_id"] in existing_ids:
        raise InvalidInputError(f"duplicate reconciliation record: {record['reconciliation_id']}")
    new_frame = pl.DataFrame([record], schema=_RECONCILIATION_SCHEMA)
    combined = pl.concat([existing, new_frame], how="vertical") if existing.height else new_frame
    _atomic_write_parquet(combined, path)
    _write_manifest_locked(root)
    result = LedgerAppendSummary(
        ok=True,
        table=LedgerTable.RECONCILIATIONS,
        num_rows_added=1,
        num_rows_skipped=0,
        num_rows=combined.height,
        path=path,
    )
    return build_view(
        LedgerAppendSummaryView,
        result,
        markdown=presenter.render_ledger_append_summary(
            result,
            as_of=as_of,
            source=normalized_source,
            status=normalized_status,
        ),
    )
